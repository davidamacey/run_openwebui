#!/usr/bin/env python3
"""Measure how much GPU memory and time one image or video model needs with a given offload method.

    python3 scripts/hearth_offload_probe.py flux-3-image-klein --offload module-both
    python3 scripts/hearth_offload_probe.py ltx-2.5-distilled --offload layerwise --seconds 5

It takes the model's real start command from `hearth/generated/llama-swap.yaml` (run `scripts/hearth.sh render`
first), swaps the offload flags, starts it as a throwaway container, generates once, records the peak and removes
the container. Run it with no other Hearth image or video model loaded. Results are appended to
`docs/test_results/hearth/offload_probe.jsonl`. Needs Docker, the `hearth-webui` container (it is on the model
network, the host is not) and PyYAML.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

LOG = logging.getLogger("hearth_offload_probe")
ROOT = Path(__file__).resolve().parents[1]
NAME = "hearth-offload-probe"
RESULTS = ROOT / "docs/test_results/hearth/offload_probe.jsonl"
LOAD_TIMEOUT_S = 900
# The flags each method adds; every existing offload flag is removed first. vLLM-Omni: `vllm serve --help`.
OFFLOAD: dict[str, list[str]] = {
    "none": [],
    "module-text": [
        "--diffusion-offload-config",
        '{"mode":"module","components":["text_encoder"]}',
    ],
    "module-both": [
        "--diffusion-offload-config",
        '{"mode":"module","components":["text_encoder","dit"]}',
    ],
    "layerwise": ["--enable-layerwise-offload"],
    "cpu": ["--enable-cpu-offload"],
}
_FLAGS_WITH_VALUE = {"--diffusion-offload-config"}
_FLAGS_ALONE = {"--enable-layerwise-offload", "--enable-cpu-offload"}


def probe_command(cmd: str, offload: str, cache_dir: Path) -> list[str]:
    """The llama-swap start command as a detached probe container that keeps its log after it exits."""
    args = shlex.split(cmd.replace("${env.HEARTH_CACHE_ROOT}", str(cache_dir)))
    kept: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in _FLAGS_WITH_VALUE:
            skip = True
        elif arg not in _FLAGS_ALONE and arg != "--rm":
            kept.append(arg)
    kept[kept.index("--name") + 1] = NAME
    kept.insert(2, "-d")
    return kept + OFFLOAD[offload]


def gpu_of(args: list[str]) -> str:
    return args[args.index("--gpus") + 1].split("=")[1].strip('"')


def used_mib(gpu: str) -> int:
    out = subprocess.run(
        [
            "nvidia-smi",
            "-i",
            gpu,
            "--query-gpu=memory.used",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return int(out.strip())


def running() -> bool:
    out = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Status}}", NAME],
        capture_output=True,
        text=True,
        check=False,
    )
    return out.stdout.strip() == "running"


def inside(code: str, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "exec", "-i", "hearth-webui", "python3", "-c", code],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def client_code(kind: str, model: str, seconds: int) -> str:
    """Python run inside the web container: one generation, printing `ok` or `failed: ...`."""
    base = f"http://{NAME}:8000/v1"
    if kind == "image":
        body = {
            "model": model,
            "prompt": "a watercolour of a dog on a beach",
            "size": "1024x1024",
        }
        return f"""
import json, urllib.request
r = urllib.request.Request('{base}/images/generations', data=json.dumps({body!r}).encode(),
                           headers={{'Content-Type': 'application/json'}})
try:
    json.loads(urllib.request.urlopen(r, timeout=1500).read())['data'][0]; print('ok')
except Exception as e:
    print('failed:', str(e)[:300])
"""
    fields = {
        "model": model,
        "prompt": "waves on a beach",
        "seconds": str(seconds),
        "size": "960x544",
    }
    return f"""
import json, time, urllib.request, uuid
edge = uuid.uuid4().hex
body = ''.join(f'--{{edge}}\\r\\nContent-Disposition: form-data; name="{{k}}"\\r\\n\\r\\n{{v}}\\r\\n' for k, v in {fields!r}.items())
body += f'--{{edge}}--\\r\\n'
try:
    r = urllib.request.Request('{base}/videos', data=body.encode(), headers={{'Content-Type': f'multipart/form-data; boundary={{edge}}'}})
    job = json.loads(urllib.request.urlopen(r, timeout=60).read())['id']
    for _ in range(360):
        state = json.loads(urllib.request.urlopen(f'{base}/videos/{{job}}', timeout=30).read())['status']
        if state in ('completed', 'succeeded', 'failed'):
            print('ok' if state != 'failed' else 'failed: job failed'); break
        time.sleep(5)
    else:
        print('failed: timed out')
except Exception as e:
    print('failed:', str(e)[:300])
"""


def last_error() -> str:
    log = subprocess.run(
        ["docker", "logs", NAME], capture_output=True, text=True, check=False
    )
    lines = [
        line
        for line in (log.stdout + log.stderr).splitlines()
        if "Error:" in line and "parsing config" not in line
    ]
    return lines[-1][-300:] if lines else "the container exited without an error line"


def probe(args: list[str], kind: str, model: str, seconds: int) -> dict:
    """Start, load, generate once and measure; the container is removed whatever happens."""
    gpu = gpu_of(args)
    row: dict = {"model": model, "gpu": gpu, "baseline_mib": used_mib(gpu)}
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True, check=False)
    started = time.monotonic()
    peak = row["baseline_mib"]
    try:
        subprocess.run(args, capture_output=True, text=True, check=True)
        health = f"import urllib.request;urllib.request.urlopen('http://{NAME}:8000/health', timeout=3)"
        while running() and inside(health, 30).returncode:
            if time.monotonic() - started > LOAD_TIMEOUT_S:
                return row | {"result": "failed: did not load in time"}
            peak = max(peak, used_mib(gpu))
            time.sleep(5)
        row["load_s"] = round(time.monotonic() - started)
        if not running():
            return row | {"result": f"failed: {last_error()}"}
        began = time.monotonic()
        client = subprocess.Popen(
            [
                "docker",
                "exec",
                "-i",
                "hearth-webui",
                "python3",
                "-c",
                client_code(kind, model, seconds),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        while client.poll() is None:
            peak = max(peak, used_mib(gpu))
            time.sleep(1)
        out = (client.stdout.read() if client.stdout else "").strip()
        row["generate_s"] = round(time.monotonic() - began)
        return row | {"result": out if running() else f"failed: {last_error()}"}
    finally:
        row["added_peak_mib"] = max(peak, used_mib(gpu)) - row["baseline_mib"]
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True, check=False)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("model")
    parser.add_argument("--offload", choices=sorted(OFFLOAD), required=True)
    parser.add_argument("--seconds", type=int, default=5, help="video length")
    options = parser.parse_args(argv)
    config = yaml.safe_load((ROOT / "hearth/generated/llama-swap.yaml").read_text())
    if options.model not in config["models"]:
        LOG.error(
            "unknown model %s; rendered: %s", options.model, ", ".join(config["models"])
        )
        return 2
    cache = Path(tempfile.mkdtemp(prefix="hearth-probe-", dir=os.environ.get("TMPDIR")))
    args = probe_command(config["models"][options.model]["cmd"], options.offload, cache)
    kind = "video" if options.model.startswith("ltx") else "image"
    row = probe(args, kind, options.model, options.seconds) | {
        "offload": options.offload,
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS.open("a") as handle:
        handle.write(json.dumps(row) + "\n")
    print(json.dumps(row))
    return 0 if row["result"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
