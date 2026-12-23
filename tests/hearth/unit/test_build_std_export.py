"""scripts/hearth_build_std.sh: the owner's kit for the sandbox, committed files only, allow-listed and scanned."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/hearth_build_std.sh"
KIT = Path(os.environ.get("HEARTH_KIT_REPO", "/mnt/nvm/repos/claude-setup"))
SKILLS = [
    "codebase-audit",
    "docker-dev",
    "docs-vs-code",
    "env-audit",
    "migration-safety",
    "ratchet-guards",
    "repo-bootstrap",
    "smart-commit",
    "test-integrity-guards",
]
LAN_ADDRESS = "192.168.7.9"  # public-scan: ok (a made-up test address)


def git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
    }
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout.strip()


def add(repo: Path, name: str, text: str = "content\n") -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)


def commit(repo: Path) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "chore: x")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def kit(tmp_path: Path) -> Path:
    repo = tmp_path / "kit"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for name in (
        "standards/01.md",
        "rules/python.md",
        "templates/pre-commit/10-base.yaml",
        "scripts/bootstrap_repo.py",
        "scripts/kit.py",
        "scripts/standards_drift.py",
        "scripts/shared_memory_link.py",
        "setup/machines.toml",
        "docs/plans/p.md",
        "tests/test_x.py",
        "codex/AGENTS.md",
        "skills/memory-dream/SKILL.md",
        "skills/codebase-audit/references/bug-triage.md",
        "skills/codebase-audit/references/dead-code.md",
    ):
        add(repo, name)
    for skill in SKILLS:
        add(repo, f"skills/{skill}/SKILL.md", f"---\ndescription: {skill}\n---\n")
    commit(repo)
    return repo


def export(kit: Path, out: Path, rev: str | None = None):
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(out.parent),
        "HEARTH_KIT_REPO": str(kit),
        "HEARTH_STD_OUT": str(out),
    }
    if rev:
        env["HEARTH_KIT_REV"] = rev
    return subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=120,
    )


def files(out: Path) -> set[str]:
    return {str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()}


def test_only_the_allow_listed_parts_are_exported(kit, tmp_path):
    out = tmp_path / "std"
    result = export(kit, out, git(kit, "rev-parse", "HEAD"))

    assert result.returncode == 0, result.stderr
    got = files(out)
    assert {"standards/01.md", "rules/python.md", "scripts/bootstrap_repo.py"} <= got
    assert {f"skills/{s}/SKILL.md" for s in SKILLS} <= got
    assert {"tools/screenshot.sh", "tools/dump_dom.sh", "KIT_REV"} <= got
    assert "skills/codebase-audit/references/dead-code.md" in got
    for private in (
        "setup/machines.toml",
        "docs/plans/p.md",
        "tests/test_x.py",
        "codex/AGENTS.md",
        "scripts/shared_memory_link.py",
        "skills/memory-dream/SKILL.md",
        "skills/codebase-audit/references/bug-triage.md",
    ):
        assert private not in got


def test_the_pinned_commit_is_exported_not_the_working_tree(kit, tmp_path):
    pinned = git(kit, "rev-parse", "HEAD")
    add(kit, "rules/later.md")
    commit(kit)
    add(kit, "rules/uncommitted.md")
    out = tmp_path / "std"

    assert export(kit, out, pinned).returncode == 0
    assert "rules/later.md" not in files(out)
    assert "rules/uncommitted.md" not in files(out)
    assert (out / "KIT_REV").read_text().strip() == pinned


@pytest.mark.parametrize(
    "text",
    [f"host is {LAN_ADDRESS}\n", "mail " + "someone" + "@" + "real-domain.net\n"],
    ids=["lan-address", "email"],
)
def test_private_details_stop_the_export(kit, tmp_path, text):
    add(kit, "rules/leak.md", text)
    out = tmp_path / "std"

    result = export(kit, out, commit(kit))

    assert result.returncode != 0
    assert "rules/leak.md" in result.stdout + result.stderr
    assert not out.exists()


def test_a_missing_listed_part_stops_the_export(kit, tmp_path):
    git(kit, "rm", "-q", "-r", "skills/env-audit")
    out = tmp_path / "std"
    assert export(kit, out, commit(kit)).returncode != 0
    assert not out.exists()


def test_an_earlier_export_is_replaced_but_another_folder_is_never_removed(
    kit, tmp_path
):
    rev = git(kit, "rev-parse", "HEAD")
    out = tmp_path / "std"
    assert export(kit, out, rev).returncode == 0
    (out / "rules/stale.md").write_text("old")
    assert export(kit, out, rev).returncode == 0
    assert not (out / "rules/stale.md").exists()

    other = tmp_path / "photos"
    other.mkdir()
    (other / "keep").write_text("mine")
    assert export(kit, other, rev).returncode != 0
    assert (other / "keep").read_text() == "mine"


@pytest.mark.checkout
def test_the_real_kit_at_the_pinned_commit_exports_clean(tmp_path):
    assert (KIT / ".git").exists(), "set HEARTH_KIT_REPO"
    out = tmp_path / "std"

    result = export(KIT, out)

    assert result.returncode == 0, result.stdout + result.stderr
    skills = sorted(p.name for p in (out / "skills").iterdir())
    assert skills == SKILLS
    for skill in skills:
        head = (out / f"skills/{skill}/SKILL.md").read_text().split("---")[1]
        assert "\ndescription:" in head, f"OpenCode does not offer {skill} without one"
    assert not (out / "setup").exists()


def test_the_global_instructions_name_the_kit_and_the_limits():
    text = (ROOT / "hearth/build/AGENTS.global.md").read_text()
    for needed in (
        "/opt/std",
        "hearth-new-project",
        "hearth-check",
        "docs/PROGRESS.md",
        "git push",
        "Docker",
        "untrusted",
        "--no-ff",
        "/opt/std/tools/screenshot.sh",
    ):
        assert needed in text, needed


def test_the_page_tools_use_the_system_chromium_in_the_sandbox(tmp_path):
    chromium = tmp_path / "bin/chromium"
    chromium.parent.mkdir()
    chromium.write_text('#!/bin/sh\necho "<html>$*</html>"\n')
    chromium.chmod(0o755)
    env = {"PATH": f"{chromium.parent}:/usr/bin:/bin", "HOME": str(tmp_path)}
    for name, args in (("dump_dom.sh", []), ("screenshot.sh", ["shot.png"])):
        result = subprocess.run(
            ["bash", str(ROOT / "opencode/labboard_tools" / name), "http://x/", *args],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        assert "--headless=new" in result.stdout
