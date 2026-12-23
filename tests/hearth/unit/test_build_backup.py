"""scripts/hearth_build_backup.sh: nightly bundles of the sandbox's projects, written by the host.

The projects are written by the agent, so the host must not run anything from them or follow them elsewhere.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/hearth_build_backup.sh"
ENV = {
    "PATH": "/usr/bin:/bin",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.org",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.org",
}


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True, env=ENV
    ).stdout.strip()


def make_project(folder: Path, name: str, commits: bool = True) -> Path:
    repo = folder / name
    git("init", "-q", "-b", "main", str(repo))
    if commits:
        (repo / "a.txt").write_text(name)
        git("-C", str(repo), "add", "-A")
        git("-C", str(repo), "commit", "-q", "-m", "chore: x")
        git("-C", str(repo), "tag", "base")
    return repo


@pytest.fixture
def box(tmp_path: Path):
    projects, backups = tmp_path / "projects", tmp_path / "backups"
    projects.mkdir()

    def run(**extra: str):
        return subprocess.run(
            ["bash", str(SCRIPT)],
            capture_output=True,
            text=True,
            check=False,
            env={
                **ENV,
                "HOME": str(tmp_path),
                "HEARTH_BUILD_PROJECTS": str(projects),
                "HEARTH_BUILD_BACKUPS": str(backups),
                **extra,
            },
            timeout=120,
        )

    run.projects, run.backups, run.root = projects, backups, tmp_path
    return run


def bundles(box, name: str) -> list[Path]:
    return sorted((box.backups / name).glob("*.bundle"))


def test_each_project_becomes_a_bundle_that_clones_back(box):
    make_project(box.projects, "chores")
    make_project(box.projects, "empty", commits=False)
    (box.projects / "notes").mkdir()

    result = box()

    assert result.returncode == 0, result.stderr
    (bundle,) = bundles(box, "chores")
    restored = box.root / "restored"
    git("clone", "-q", str(bundle), str(restored))
    assert (restored / "a.txt").read_text() == "chores"
    assert git("-C", str(restored), "tag") == "base"
    assert not (box.backups / "empty").exists()
    assert not (box.backups / "notes").exists()


def test_only_the_newest_bundles_are_kept(box):
    make_project(box.projects, "chores")
    old = box.backups / "chores"
    old.mkdir(parents=True)
    for day in range(1, 21):
        (old / f"2020-01-{day:02d}.bundle").write_text("old")

    assert box().returncode == 0

    kept = [p.name for p in bundles(box, "chores")]
    assert len(kept) == 14
    assert "2020-01-07.bundle" not in kept and "2020-01-08.bundle" in kept


def test_symlinks_out_of_the_projects_folder_are_not_followed(box):
    outside = make_project(box.root, "private-repo")
    os.symlink(outside, box.projects / "linked")
    trick = box.projects / "trick"
    trick.mkdir()
    os.symlink(outside / ".git", trick / ".git")
    pointer = box.projects / "pointer"
    pointer.mkdir()
    (pointer / ".git").write_text(f"gitdir: {outside}/.git\n")

    result = box()

    assert result.returncode == 0, result.stderr
    assert not box.backups.exists() or list(box.backups.iterdir()) == []


def test_nothing_in_a_projects_git_config_is_run(box):
    repo = make_project(box.projects, "chores")
    marker = box.root / "ran"
    hook = box.root / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    shutil.copy(hook, repo / ".git/hooks/reference-transaction")
    git("-C", str(repo), "config", "core.fsmonitor", str(hook))

    assert box().returncode == 0
    assert bundles(box, "chores")
    assert not marker.exists()


def test_one_broken_project_does_not_stop_the_others_and_is_reported(box):
    broken = make_project(box.projects, "broken")
    for obj in (broken / ".git/objects").rglob("*"):
        if obj.is_file():
            obj.chmod(0o644)
            obj.write_bytes(b"junk")
    make_project(box.projects, "chores")

    result = box()

    assert result.returncode != 0
    assert "broken" in result.stderr
    assert bundles(box, "chores")
    assert bundles(box, "broken") == []
    assert list((box.backups / "broken").glob("*")) == []


def test_the_data_folder_is_read_from_dotenv_without_loading_it(box, tmp_path):
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, checkout / "scripts")
    (checkout / ".env").write_text(
        f"HEARTH_DATA={tmp_path}/data\nOTHER=$(touch {tmp_path}/evaluated)\n"
    )
    make_project(box.projects, "chores")
    result = subprocess.run(
        ["bash", str(checkout / "scripts/hearth_build_backup.sh")],
        capture_output=True,
        text=True,
        check=False,
        env={**ENV, "HEARTH_BUILD_PROJECTS": str(box.projects)},
    )
    assert result.returncode == 0, result.stderr
    assert list((tmp_path / "data/build-backups/chores").glob("*.bundle"))
    assert not (tmp_path / "evaluated").exists()


def test_the_timer_runs_the_script_nightly():
    service = (ROOT / "systemd/hearth-build-backup.service").read_text()
    timer = (ROOT / "systemd/hearth-build-backup.timer").read_text()
    assert "run_openwebui/scripts/hearth_build_backup.sh" in service
    assert "Type=oneshot" in service
    assert "OnCalendar=" in timer and "Persistent=true" in timer
    assert os.access(SCRIPT, os.X_OK)
