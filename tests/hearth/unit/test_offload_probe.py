"""Unit tests for scripts/hearth_offload_probe.py: the command it builds (no Docker, no GPU)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "hearth_offload_probe.py"
spec = importlib.util.spec_from_file_location("hearth_offload_probe", SCRIPT)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

CMD = (
    'docker run --rm --init --name hearth-m-x --gpus "device=0" -v ${env.HEARTH_CACHE_ROOT}/x:/c img vllm serve /model '
    '--diffusion-offload-config \'{"mode":"module","components":["text_encoder"]}\' --enable-layerwise-offload --port 8000'
)


def test_the_probe_keeps_the_log_and_replaces_every_offload_flag(tmp_path):
    args = probe.probe_command(CMD, "module-both", tmp_path)

    assert args[:3] == ["docker", "run", "-d"] and "--rm" not in args
    assert args[args.index("--name") + 1] == probe.NAME
    assert f"{tmp_path}/x:/c" in args
    assert "--enable-layerwise-offload" not in args
    assert args.count("--diffusion-offload-config") == 1
    assert '"dit"' in args[args.index("--diffusion-offload-config") + 1]
    assert args[args.index("--port") + 1] == "8000"


def test_no_offload_leaves_no_offload_flag(tmp_path):
    args = probe.probe_command(CMD, "none", tmp_path)
    assert not [a for a in args if a.startswith(("--diffusion-offload", "--enable-"))]
    assert probe.gpu_of(args) == "0"
