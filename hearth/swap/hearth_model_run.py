#!/usr/bin/env python3
"""Run one model container under a gpu-lease: llama-swap's `cmd` when HEARTH_GPU_LEASE_DIR is set.

    hearth-model-run --holder hearth:<id> --mib N --gpus 2,0 --container hearth-m-<id>
                     --ready-url http://hearth-m-<id>:8000/health -- docker run ... "device=@GPU@" ...
                     --gpu-memory-utilization @GPU_UTIL@ ...

1. Acquire a lease (the GPU with most room among --gpus); on no room or reserved, exit with the
   tool's code and never start the container, so llama-swap reports a failed start.
2. Put the GPU's UUID in place of @GPU@ and N over the card's memory (rounded up to 0.01, as
   hearth_render does for a fixed GPU) in place of @GPU_UTIL@, then run the command as a child.
3. While it runs: renew every ttl/3, mark the lease loaded once --ready-url answers, and when the
   GPU is reserved by another app (OpenTranscribe) or the lease is gone, stop the container.
4. When the child exits (llama-swap's cmdStop, a crash or a yield), release the lease and exit
   with the child's code. If llama-swap SIGKILLs us, the lease lapses after its ttl.

The lease tool is the open-suite `gpu_lease.py` (stdlib), mounted at /opt/gpu-lease; GPU_LEASE_CMD
overrides how it is called. Python stdlib only.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

GPU_PLACEHOLDER = "@GPU@"
UTIL_PLACEHOLDER = "@GPU_UTIL@"
DEFAULT_TOOL = "python3 /opt/gpu-lease/gpu_lease.py"
EXIT_RESERVED = 4
EXIT_NOT_HELD = 5
STOP_TIMEOUT_S = 30
TOOL_TIMEOUT_S = 60


def log(message: str) -> None:
    print(f"hearth-model-run: {message}", file=sys.stderr, flush=True)


def tool(
    *args: str, timeout: float = TOOL_TIMEOUT_S
) -> subprocess.CompletedProcess[str]:
    cmd = [*shlex.split(os.environ.get("GPU_LEASE_CMD", DEFAULT_TOOL)), *args]
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False
    )


def utilization(mib: int, total_mib: int) -> str:
    return f"{min(1.0, math.ceil(mib / total_mib * 100) / 100):.2f}"


def fill(cmd: list[str], uuid: str, util: str) -> list[str]:
    return [
        a.replace(GPU_PLACEHOLDER, uuid).replace(UTIL_PLACEHOLDER, util) for a in cmd
    ]


def ready(url: str | None) -> bool:
    if not url:
        return True
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def stop_container(name: str) -> None:
    result = subprocess.run(
        ["docker", "stop", "-t", str(STOP_TIMEOUT_S), name],
        capture_output=True,
        text=True,
        timeout=STOP_TIMEOUT_S + 30,
        check=False,
    )
    if result.returncode != 0:
        log(f"docker stop {name} failed: {result.stderr.strip()}")


def supervise(
    child: subprocess.Popen[bytes], lease_id: str, args: argparse.Namespace
) -> int:
    """Renew until the child exits; stop the container once if the lease says to leave."""
    tick = max(0.2, min(5.0, args.ttl / 3))
    next_renew = time.monotonic() + args.ttl / 3
    loaded = False
    stopping = False
    while True:
        try:
            return child.wait(timeout=tick)
        except subprocess.TimeoutExpired:
            pass
        if stopping:
            continue
        just_loaded = not loaded and ready(args.ready_url)
        if not just_loaded and time.monotonic() < next_renew:
            continue
        renew = tool("renew", lease_id, *(["--loaded"] if just_loaded else []))
        next_renew = time.monotonic() + args.ttl / 3
        if renew.returncode == 0:
            loaded = loaded or just_loaded
        elif renew.returncode in (EXIT_RESERVED, EXIT_NOT_HELD):
            log(f"{renew.stderr.strip()}; stopping {args.container}")
            stopping = True
            stop_container(args.container)
        else:
            log(f"renew failed (exit {renew.returncode}): {renew.stderr.strip()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--holder", required=True)
    parser.add_argument("--mib", type=int, required=True)
    parser.add_argument(
        "--gpus", required=True, help="candidate host GPU indexes, e.g. 2,0"
    )
    parser.add_argument(
        "--container", required=True, help="container name, for docker stop"
    )
    parser.add_argument("--ready-url", help="answers 200 once the model is loaded")
    parser.add_argument("--ttl", type=float, default=120)
    parser.add_argument(
        "--wait", type=float, default=60, help="seconds to wait for room"
    )
    parser.add_argument("cmd", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        parser.error("the model command goes after --")

    got = tool(
        "acquire",
        "--holder",
        args.holder,
        "--mib",
        str(args.mib),
        "--gpus",
        args.gpus,
        "--ttl",
        str(args.ttl),
        "--wait",
        str(args.wait),
        "--json",
        timeout=args.wait + TOOL_TIMEOUT_S,
    )
    if got.returncode != 0:
        log(
            f"no GPU lease for {args.holder} (exit {got.returncode}): {got.stderr.strip()}"
        )
        return got.returncode
    lease = json.loads(got.stdout)
    lease_id = lease["lease_id"]
    log(f"{args.holder}: lease {lease_id} on GPU {lease['gpu']} ({args.mib} MiB)")
    try:
        child = subprocess.Popen(
            fill(cmd, lease["uuid"], utilization(args.mib, lease["total_mib"]))
        )

        def forward(signum: int, _frame: object) -> None:
            child.send_signal(signum)

        signal.signal(signal.SIGTERM, forward)
        signal.signal(signal.SIGINT, forward)
        return supervise(child, lease_id, args)
    finally:
        done = tool("release", lease_id)
        if done.returncode != 0:
            log(f"release {lease_id} failed: {done.stderr.strip()}")


if __name__ == "__main__":
    raise SystemExit(main())
