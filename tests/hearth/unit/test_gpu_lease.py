"""GPU leases for image and video models: render, registry check, compose overlay, hearth.sh, and
hearth/swap/hearth_model_run.py run for real against a fake lease tool, a fake docker and a fake model."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml
from conftest import ROOT, make_models_root
from hearth_gateway.registry import RegistryError, _check_references
from hearth_gateway.render import render_all

WRAPPER = ROOT / "hearth/swap/hearth_model_run.py"


def _cmd(registry, profile, env, model="flux-3-image-klein") -> list[str]:
    cfg = yaml.safe_load(render_all(registry, profile, env)["llama-swap.yaml"])
    return shlex.split(cfg["models"][model]["cmd"])


@pytest.fixture
def env(tmp_path, registry):
    return {"HEARTH_MODELS_ROOT": str(make_models_root(tmp_path, registry))}


# --- render -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "gpus"), [("one-card", "0,2"), ("two-card", "2,0"), ("home", "2,0")]
)
def test_with_leases_the_command_goes_through_the_wrapper(registry, env, profile, gpus):
    tokens = _cmd(registry, profile, {**env, "HEARTH_GPU_LEASE_DIR": "/state"})
    head = tokens[: tokens.index("--")]
    assert head[0] == "hearth-model-run"
    opts = dict(zip(head[1::2], head[2::2], strict=True))
    place = registry["models"]["flux-3-image-klein"]["placement"][profile]
    assert opts == {
        "--holder": "hearth:flux-3-image-klein",
        "--mib": str(place["vram_mb"]),
        "--gpus": gpus,
        "--container": "hearth-m-flux-3-image-klein",
        "--ready-url": "http://hearth-m-flux-3-image-klein:8000/health",
    }
    inner = tokens[tokens.index("--") + 1 :]
    assert inner[:2] == ["docker", "run"]
    assert inner[inner.index("--gpus") + 1] == "device=@GPU@"
    assert inner[inner.index("--gpu-memory-utilization") + 1] == "@GPU_UTIL@"


def test_without_leases_the_command_is_unchanged(registry, env):
    plain = _cmd(registry, "two-card", env)
    assert plain[:2] == ["docker", "run"]
    assert plain[plain.index("--gpus") + 1] == "device=2"
    # Leases also need lease_gpus in the profile; without them the fixed GPU stays.
    del registry["profiles"]["two-card"]["lease_gpus"]
    assert (
        _cmd(registry, "two-card", {**env, "HEARTH_GPU_LEASE_DIR": "/state"}) == plain
    )


def test_lease_gpus_must_exist(registry):
    registry["profiles"]["home"]["lease_gpus"] = [2, 7]
    with pytest.raises(RegistryError, match="lease_gpus: gpu 7"):
        _check_references(registry)


# --- compose overlay and hearth.sh --------------------------------------------------------


def test_overlay_gives_swap_nvidia_smi_and_the_lease_folders():
    svc = yaml.safe_load((ROOT / "compose/hearth-gpu-lease.yaml").read_text())[
        "services"
    ]["hearth-swap"]
    assert svc["runtime"] == "nvidia"
    assert svc["environment"]["NVIDIA_DRIVER_CAPABILITIES"] == "utility"
    assert svc["environment"]["GPU_LEASE_DIR"] == "/var/lib/gpu-lease"
    assert svc["user"].startswith("10002:${HEARTH_GPU_LEASE_GID")
    mounts = [v.split(":")[1] for v in (m.split("}", 1)[-1] for m in svc["volumes"])]
    assert mounts == ["/opt/gpu-lease", "/var/lib/gpu-lease"]
    assert svc["volumes"][0].endswith(":ro")


def test_swap_image_ships_the_wrapper():
    text = (ROOT / "hearth/swap/Dockerfile").read_text()
    assert "hearth_model_run.py /usr/local/bin/hearth-model-run" in text
    assert "FROM python:3.12-slim@sha256:" in text


@pytest.fixture
def hearth(tmp_path, registry):
    repo = tmp_path / "repo"
    for part in ("scripts", "compose", "hearth"):
        shutil.copytree(
            ROOT / part,
            repo / part,
            ignore=shutil.ignore_patterns("generated", "__pycache__"),
        )
    shutil.copy(ROOT / "docker-compose.yaml", repo)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    log.touch()
    (bin_dir / "docker").write_text(
        '#!/bin/sh\necho "gid=${HEARTH_GPU_LEASE_GID:-} $*" >> "$FAKE_DOCKER_LOG"\n'
    )
    (bin_dir / "nvidia-smi").write_text("#!/bin/sh\nexit 0\n")
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    tool_dir = tmp_path / "gpu-lease"
    tool_dir.mkdir()
    (tool_dir / "gpu_lease.py").write_text("")
    models = make_models_root(tmp_path, registry)

    def run(*args: str, lease: bool = True, init: bool = True):
        lines = ["HEARTH_API_KEY=api", f"HEARTH_DATA={tmp_path / 'data'}"]
        lines += [f"HEARTH_MODELS_ROOT={models}", "HEARTH_PROFILE=home"]
        if lease:
            lines += [
                f"HEARTH_GPU_LEASE_DIR={state}",
                f"HEARTH_GPU_LEASE_TOOL={tool_dir}",
            ]
        if init:
            (state / "gpus.json").write_text("{}")
        (repo / ".env").write_text("\n".join(lines) + "\n")
        result = subprocess.run(
            ["bash", str(repo / "scripts/hearth.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
            env={
                "PATH": f"{bin_dir}:{Path(sys.executable).parent}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                "FAKE_DOCKER_LOG": str(log),
                # keeps the script's default off the machine's real lease state
                "HEARTH_SUITE_DIR": str(tmp_path / "no-suite"),
            },
        )
        return result, [c for c in log.read_text().splitlines() if " compose " in c]

    run.repo, run.state = repo, state
    return run


@pytest.mark.parametrize("lease", [False, True], ids=["off", "on"])
def test_up_adds_the_overlay_and_renders_the_wrapper_only_with_leases(hearth, lease):
    result, calls = hearth("up", lease=lease)
    assert result.returncode == 0, result.stderr
    (up,) = [c for c in calls if " up " in c]
    assert ("-f compose/hearth-gpu-lease.yaml" in up) is lease
    gid = str(os.stat(hearth.state).st_gid)
    assert up.startswith(f"gid={gid if lease else ''} ")
    swap = (hearth.repo / "hearth/generated/llama-swap.yaml").read_text()
    assert ("hearth-model-run" in swap) is lease


def test_up_refuses_leases_before_init(hearth):
    result, calls = hearth("up", init=False)
    assert result.returncode != 0
    assert "gpu_lease.py init" in result.stderr
    assert calls == []


# --- hearth-model-run ---------------------------------------------------------------------

FAKE_TOOL = """
import json, os, sys
cmd = sys.argv[1]
with open(os.environ["LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
code = int(os.environ.get("CODE_" + cmd.upper(), "0"))
if code:
    sys.exit(code)
if cmd == "acquire":
    print(json.dumps({"lease_id": "L1", "gpu": 2, "uuid": "GPU-cccc", "local_index": 2,
                      "total_mib": 49140, "free_mib": 48000}))
"""

# The model: records its argv, exits when a stop file appears (what `docker stop` does) or on SIGTERM.
FAKE_MODEL = """
import json, os, signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
open(os.environ["ARGV"], "w").write(json.dumps(sys.argv[1:]))
for _ in range(600):
    if os.path.exists(os.environ["STOP"]):
        sys.exit(0)
    time.sleep(0.05)
sys.exit(0)
"""


class Wrapper:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        (tmp / "tool.py").write_text(FAKE_TOOL)
        (tmp / "model.py").write_text(FAKE_MODEL)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").write_text(
            f'#!/bin/sh\necho "$*" >> {tmp}/docker.log\ntouch {tmp}/stop\n'
        )
        (bin_dir / "docker").chmod(0o755)
        self.env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "GPU_LEASE_CMD": f"{sys.executable} -I {tmp / 'tool.py'}",
            "LOG": str(tmp / "tool.log"),
            "ARGV": str(tmp / "argv.json"),
            "STOP": str(tmp / "stop"),
        }

    def start(self, *extra: str, ttl: str = "0.6", **env: str) -> subprocess.Popen[str]:
        args = [
            sys.executable,
            "-I",
            str(WRAPPER),
            "--holder",
            "hearth:flux",
            "--mib",
            "22528",
        ]
        args += [
            "--gpus",
            "2,0",
            "--container",
            "hearth-m-flux",
            "--ttl",
            ttl,
            *extra,
            "--",
        ]
        args += [
            sys.executable,
            "-I",
            str(self.tmp / "model.py"),
            "--gpus",
            "device=@GPU@",
        ]
        args += ["--gpu-memory-utilization", "@GPU_UTIL@"]
        return subprocess.Popen(
            args, env={**self.env, **env}, stderr=subprocess.PIPE, text=True
        )

    def tool_calls(self) -> list[list[str]]:
        path = self.tmp / "tool.log"
        return (
            [json.loads(line) for line in path.read_text().splitlines()]
            if path.exists()
            else []
        )

    def stop_model(self) -> None:
        (self.tmp / "stop").touch()

    def wait_for(self, predicate, timeout: float = 20) -> None:
        deadline = time.monotonic() + timeout
        while not predicate():
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.05)


@pytest.fixture
def wrapper(tmp_path):
    return Wrapper(tmp_path)


def test_wrapper_fills_the_gpu_renews_and_releases(wrapper):
    proc = wrapper.start()
    wrapper.wait_for(lambda: (wrapper.tmp / "argv.json").exists())
    argv = json.loads((wrapper.tmp / "argv.json").read_text())
    # 22528 / 49140 = 0.458 -> 0.46, as hearth_render rounds for a fixed GPU
    assert argv == ["--gpus", "device=GPU-cccc", "--gpu-memory-utilization", "0.46"]
    wrapper.wait_for(lambda: sum(c[0] == "renew" for c in wrapper.tool_calls()) >= 2)
    wrapper.stop_model()
    assert proc.wait(timeout=20) == 0
    calls = wrapper.tool_calls()
    acquire = calls[0]
    assert acquire[:7] == [
        "acquire",
        "--holder",
        "hearth:flux",
        "--mib",
        "22528",
        "--gpus",
        "2,0",
    ]
    # No --ready-url: the first renew marks the lease loaded, later ones only extend it.
    renews = [c for c in calls if c[0] == "renew"]
    assert renews[0] == ["renew", "L1", "--loaded"] and renews[1] == ["renew", "L1"]
    assert calls[-1] == ["release", "L1"]


def test_wrapper_marks_loaded_only_once_the_model_answers(wrapper):
    healthy = threading.Event()

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if healthy.is_set() else 503)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/health"
        proc = wrapper.start("--ready-url", url)
        wrapper.wait_for(
            lambda: sum(c[0] == "renew" for c in wrapper.tool_calls()) >= 1
        )
        assert all("--loaded" not in c for c in wrapper.tool_calls())
        healthy.set()
        wrapper.wait_for(lambda: ["renew", "L1", "--loaded"] in wrapper.tool_calls())
        wrapper.stop_model()
        assert proc.wait(timeout=20) == 0
    finally:
        server.shutdown()


@pytest.mark.parametrize("code", [3, 4])
def test_no_lease_means_no_container(wrapper, code):
    proc = wrapper.start(CODE_ACQUIRE=str(code))
    assert proc.wait(timeout=20) == code
    assert not (wrapper.tmp / "argv.json").exists()
    assert [c[0] for c in wrapper.tool_calls()] == ["acquire"]


@pytest.mark.parametrize("code", [4, 5], ids=["reserved", "lease-gone"])
def test_wrapper_stops_the_model_when_told_to_leave(wrapper, code):
    proc = wrapper.start(CODE_RENEW=str(code))
    assert proc.wait(timeout=20) == 0
    assert (wrapper.tmp / "docker.log").read_text().split() == [
        "stop",
        "-t",
        "30",
        "hearth-m-flux",
    ]
    assert wrapper.tool_calls()[-1] == ["release", "L1"]


def test_wrapper_passes_on_a_crash_exit_code_and_still_releases(wrapper):
    (wrapper.tmp / "model.py").write_text("import sys; sys.exit(7)\n")
    proc = wrapper.start(ttl="600")
    assert proc.wait(timeout=20) == 7
    assert [c[0] for c in wrapper.tool_calls()] == ["acquire", "release"]


def test_wrapper_forwards_sigterm_to_the_model(wrapper):
    proc = wrapper.start(ttl="600")
    wrapper.wait_for(lambda: (wrapper.tmp / "argv.json").exists())
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=20) == 143  # the model's own SIGTERM exit
    assert wrapper.tool_calls()[-1] == ["release", "L1"]
