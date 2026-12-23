"""scripts/hearth.sh build-sandbox and scripts/hearth_env_init.sh, run for real with a fake `docker` on PATH."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
KIT = Path(os.environ.get("HEARTH_KIT_REPO", "/mnt/nvm/repos/claude-setup"))


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def checkout(tmp_path: Path):
    """A copy of the parts hearth.sh uses, a fake docker that records its arguments, and a .env."""
    repo = tmp_path / "repo"
    for part in ("scripts", "compose", "hearth", "opencode"):
        shutil.copytree(
            ROOT / part,
            repo / part,
            ignore=shutil.ignore_patterns("generated", "std", "__pycache__"),
        )
    shutil.copy(ROOT / "docker-compose.yaml", repo)
    executable(
        tmp_path / "bin/docker",
        '#!/bin/sh\necho "$@" >> "$FAKE_DOCKER_LOG"\n',
    )
    executable(tmp_path / "bin/nvidia-smi", "#!/bin/sh\nexit 0\n")
    executable(tmp_path / "bin/curl", "#!/bin/sh\necho '{}'\n")
    log = tmp_path / "docker.log"
    log.touch()
    projects = tmp_path / "projects"

    def run(*args: str, key: bool = True, **extra: str):
        lines = ["HEARTH_API_KEY=api", f"HEARTH_DATA={tmp_path / 'data'}"]
        if key:
            lines += ["HEARTH_BUILD_KEY=build", f"HEARTH_BUILD_PROJECTS={projects}"]
        (repo / ".env").write_text("\n".join(lines) + "\n")
        env = {
            "PATH": f"{tmp_path / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "FAKE_DOCKER_LOG": str(log),
            **extra,
        }
        return subprocess.run(
            ["bash", str(repo / "scripts/hearth.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=120,
        )

    run.repo, run.projects = repo, projects
    run.calls = lambda: log.read_text().splitlines()
    return run


def compose_calls(checkout, verb: str) -> list[str]:
    return [c for c in checkout.calls() if c.startswith("compose ") and f" {verb}" in c]


@pytest.mark.parametrize("key", [False, True], ids=["without-key", "with-key"])
def test_the_sandbox_layer_is_part_of_the_stack_once_its_key_is_set(checkout, key):
    result = checkout("up", key=key)
    assert result.returncode == 0, result.stderr
    (up,) = compose_calls(checkout, "up")
    assert ("-f compose/hearth-build.yaml" in up) is key
    # a plain `up` never starts the sandbox itself
    assert not up.endswith("hearth-build")
    assert " hearth-build " not in up.split(" up ")[1]


def test_build_sandbox_needs_its_key(checkout):
    result = checkout("build-sandbox", "up", key=False)
    assert result.returncode != 0
    assert "HEARTH_BUILD_KEY" in result.stderr
    assert checkout.calls() == []


@pytest.mark.checkout
def test_build_sandbox_build_exports_the_kit_and_builds_the_image(checkout):
    result = checkout("build-sandbox", "build", HEARTH_KIT_REPO=str(KIT))
    assert result.returncode == 0, result.stderr
    assert (checkout.repo / "hearth/build/std/KIT_REV").is_file()
    (build,) = compose_calls(checkout, "build")
    assert build.endswith("build hearth-build")


def test_build_sandbox_up_makes_the_folders_and_starts_four_services(checkout):
    (checkout.repo / "hearth/build/std").mkdir()
    (checkout.repo / "hearth/build/std/KIT_REV").write_text("x\n")

    result = checkout("build-sandbox", "up", HEARTH_LOCAL_CHAT="1")

    assert result.returncode == 0, result.stderr
    assert checkout.projects.is_dir()
    assert (checkout.repo / "hearth/generated/opencode/opencode.jsonc").is_file()
    (up,) = compose_calls(checkout, "up")
    assert up.split(" up ")[1].split()[-4:] == [
        "hearth-build-egress",
        "hearth-build",
        "vllm-glimmer-gptq",
        "open-webui",
    ]


def test_build_sandbox_down_leaves_the_chat_running(checkout):
    result = checkout("build-sandbox", "down")
    assert result.returncode == 0, result.stderr
    (stop,) = compose_calls(checkout, "stop")
    assert stop.endswith("stop hearth-build hearth-build-egress")


def test_down_stops_the_sandbox_too(checkout):
    assert checkout("render").returncode == 0  # `down` uses the rendered layer list
    assert checkout("down").returncode == 0
    (stop,) = compose_calls(checkout, "stop")
    assert "hearth-build hearth-build-egress" in stop


@pytest.mark.parametrize(("limit", "warned"), [("0", True), ("50", False)])
def test_status_warns_when_the_projects_grow_large(checkout, limit, warned):
    checkout.projects.mkdir()
    (checkout.projects / "blob").write_bytes(b"x" * 4096)
    result = checkout("build-sandbox", "status", HEARTH_BUILD_WARN_GB=limit)
    assert result.returncode == 0, result.stderr
    assert ("warning" in result.stdout + result.stderr) is warned


def test_env_init_adds_a_key_of_its_own_once(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/hearth_env_init.sh", tmp_path / "scripts")

    def init():
        return subprocess.run(
            ["bash", str(tmp_path / "scripts/hearth_env_init.sh"), "hearth.invalid"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def values() -> dict[str, str]:
        lines = (tmp_path / ".env").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    first_output = init()
    first = values()
    init()

    assert re.fullmatch(r"[0-9a-f]{48}", first["HEARTH_BUILD_KEY"])
    assert first["HEARTH_BUILD_KEY"] != first["HEARTH_API_KEY"]
    assert values() == first
    assert "set HEARTH_BUILD_KEY" in first_output
    assert first["HEARTH_BUILD_KEY"] not in first_output
