"""scripts/hearth_webui_build.sh: the build arguments it hands to Docker, with a fake docker."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FAKE_DOCKER = """#!/bin/bash
if [[ "$1" == build ]]; then
    echo "$*" >>"$FAKE_DOCKER_LOG"
    cat >/dev/null
fi
"""


def _git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(
        ["git", "-C", str(repo), *identity, "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        timeout=60,
    )


def _commit(repo: Path, path: str, text: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    _git(repo, "add", path)
    _git(repo, "commit", "-m", f"change {path}")


def _build(tmp_path: Path, repo: Path) -> dict[str, str]:
    log = tmp_path / "docker.log"
    log.write_text("")
    subprocess.run(
        ["bash", str(ROOT / "scripts/hearth_webui_build.sh"), "main", "img:test"],
        check=True,
        capture_output=True,
        timeout=120,
        env={
            "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "HEARTH_WEBUI_REPO": str(repo),
            "FAKE_DOCKER_LOG": str(log),
        },
    )
    words = log.read_text().split()
    pairs = [words[i + 1] for i, word in enumerate(words) if word == "--build-arg"]
    return dict(pair.split("=", 1) for pair in pairs)


def test_a_backend_only_commit_keeps_the_frontend_hash(tmp_path):
    fake = tmp_path / "bin" / "docker"
    fake.parent.mkdir()
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    repo = tmp_path / "fork"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _commit(repo, "src/app.ts", "one")
    first = _build(tmp_path, repo)

    _commit(repo, "backend/open_webui/main.py", "two")
    backend_only = _build(tmp_path, repo)
    assert backend_only["BUILD_HASH"] != first["BUILD_HASH"]
    assert backend_only["FRONTEND_BUILD_HASH"] == first["FRONTEND_BUILD_HASH"]

    _commit(repo, "src/app.ts", "three")
    frontend = _build(tmp_path, repo)
    assert frontend["FRONTEND_BUILD_HASH"] == frontend["BUILD_HASH"]
