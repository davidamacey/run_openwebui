#!/usr/bin/env python3
"""Write settings.json into one agent run folder: everything needed to reproduce and compare the run.

    capture_run_settings.py <run-dir> <repo> <layers> <service> <model-id> [--env KEY=VALUE ...]

Records the model and OpenCode provider/model, the rendered compose service (image, vLLM flags, ports, GPU),
the image digest, the vLLM version from the server log, the GPU hardware, the reasoning/sampling config from the
repo's opencode.jsonc, and copies the prompt and spec used. Reads nothing secret.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd: list[str], env: dict[str, str] | None = None) -> str:
    """Run a command and return stdout, or an empty string when it fails."""
    import os

    full_env = {**os.environ, **(env or {})}
    done = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        env=full_env,
        timeout=120,
    )
    return done.stdout if done.returncode == 0 else ""


def strip_jsonc(text: str) -> dict:
    """Parse the JSONC OpenCode config (line comments, trailing commas)."""
    text = re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    return json.loads(text)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument("repo")
    parser.add_argument("layers")
    parser.add_argument("service")
    parser.add_argument("model_id")
    parser.add_argument("--env", action="append", default=[])
    args = parser.parse_args()

    run_dir = Path(args.run_dir)
    repo = Path(args.repo)
    env = dict(item.split("=", 1) for item in args.env)

    rendered = run(["scripts/stack.sh", args.layers, "config", "--format", "json"], env)
    service: dict = {}
    if rendered:
        service = json.loads(rendered).get("services", {}).get(args.service, {})
    image = service.get("image", "")
    digest = (
        run(["docker", "image", "inspect", image, "--format", "{{.Id}}"]).strip()
        if image
        else ""
    )
    repo_digests = (
        run(
            ["docker", "image", "inspect", image, "--format", "{{json .RepoDigests}}"]
        ).strip()
        if image
        else ""
    )

    vllm_version = ""
    log = run_dir / "server.container.log"
    if log.exists():
        match = re.search(
            r"V1 LLM engine \(v([^)]+)\)", log.read_text(errors="replace")
        )
        vllm_version = match.group(1) if match else ""

    provider_name, model_name = args.model_id.split("/", 1)
    config_text = (
        run(["git", "-C", str(repo), "show", "base:opencode.jsonc"])
        or (repo / "opencode.jsonc").read_text()
    )
    config = strip_jsonc(config_text)
    provider = config.get("providers", {}).get(provider_name, {})
    model_cfg = provider.get("models", {}).get(model_name, {})

    gpus = run(
        [
            "nvidia-smi",
            "--query-gpu=index,name,memory.total,driver_version",
            "--format=csv,noheader",
        ]
    ).strip()
    base_commit = run(["git", "-C", str(repo), "rev-parse", "base"]).strip()

    settings = {
        "model_id": args.model_id,
        "compose_layers": args.layers,
        "service": args.service,
        "env_overrides": env,
        "image": image,
        "image_id": digest,
        "image_repo_digests": json.loads(repo_digests)
        if repo_digests.startswith("[")
        else [],
        "vllm_version": vllm_version,
        "vllm_command": service.get("command"),
        "ports": service.get("ports"),
        "gpu_env": (service.get("environment") or {}).get("CUDA_VISIBLE_DEVICES"),
        "host_gpus": gpus.splitlines(),
        "opencode": {
            "reasoningEffort": (provider.get("settings") or {}).get("reasoningEffort"),
            "request_body": provider.get("body"),
            "context_limit": (model_cfg.get("limit") or {}).get("context"),
            "output_limit": (model_cfg.get("limit") or {}).get("output"),
        },
        "repo": str(repo),
        "repo_base_commit": base_commit,
        "prompt_file": "prompt.txt",
        "spec_file": "SPEC.md",
    }
    (run_dir / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    prompt = run_dir / "prompt.txt"
    if not prompt.exists():
        prompt.write_text(
            (ROOT / "docs/design/labboard2_oneshot_prompt.txt").read_text()
        )
    spec = run_dir / "SPEC.md"
    if not spec.exists():
        spec.write_text(run(["git", "-C", str(repo), "show", "base:SPEC.md"]))
    (run_dir / "opencode.jsonc").write_text(config_text)
    sys.stdout.write(f"settings written to {run_dir / 'settings.json'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
