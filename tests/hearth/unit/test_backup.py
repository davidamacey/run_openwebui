"""scripts/hearth_backup.py: nightly copy of Open WebUI's data and of the branches that exist only on this server."""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/hearth_backup.py"
GIT_ENV = {
    "PATH": "/usr/bin:/bin",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.org",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.org",
}


def load():
    spec = importlib.util.spec_from_file_location("hearth_backup", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True, env=GIT_ENV
    ).stdout.strip()


@pytest.fixture
def data(tmp_path: Path):
    """A data folder shaped like Open WebUI's, with a row that is still only in the write-ahead log."""
    folder = tmp_path / "data"
    (folder / "cache").mkdir(parents=True)
    (folder / "cache" / "model.bin").write_text("large")
    (folder / "uploads").mkdir()
    (folder / "uploads" / "photo.jpg").write_text("jpg")
    db = sqlite3.connect(folder / "webui.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute("CREATE TABLE chat (title TEXT)")
    db.execute("INSERT INTO chat VALUES ('in the log')")
    db.commit()
    yield folder
    db.close()


def archive_command(data: Path) -> list[str]:
    return [sys.executable, str(SCRIPT), "archive", str(data)]


def test_the_archive_holds_a_complete_database_and_no_cache(data, tmp_path):
    backup = load()

    target = backup.save_data(archive_command(data), tmp_path / "out")

    with tarfile.open(target) as tar:
        names = set(tar.getnames())
        tar.extract("webui.db", tmp_path / "restored", filter="data")
    assert {"webui.db", "uploads/photo.jpg"} <= names
    assert not [
        n for n in names if n.startswith("cache") or n.endswith(("-wal", "-shm"))
    ]
    restored = sqlite3.connect(tmp_path / "restored" / "webui.db")
    assert restored.execute("SELECT title FROM chat").fetchall() == [("in the log",)]
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


@pytest.mark.parametrize(
    "command",
    [
        [sys.executable, "-c", "raise SystemExit(3)"],
        [sys.executable, "-c", "print('not an archive')"],
    ],
    ids=["command-fails", "output-is-not-an-archive"],
)
def test_a_bad_copy_is_reported_and_leaves_nothing_behind(command, tmp_path):
    backup = load()

    with pytest.raises(backup.BackupError):
        backup.save_data(command, tmp_path / "out")

    assert list((tmp_path / "out").iterdir()) == []


def test_only_the_oldest_dated_folders_are_pruned(tmp_path):
    backup = load()
    for day in range(1, 18):
        (tmp_path / f"2026-11-{day:02d}").mkdir()
    (tmp_path / "keep-me").mkdir()

    backup.prune(tmp_path, keep=14)

    left = sorted(p.name for p in tmp_path.iterdir())
    assert left[0] == "2026-11-04"
    assert len(left) == 15
    assert "keep-me" in left


def test_a_run_writes_the_data_and_a_verified_bundle_of_each_repo(data, tmp_path):
    backup = load()
    repo = tmp_path / "repo"
    git("init", "-q", "-b", "main", str(repo))
    (repo / "a.txt").write_text("a")
    git("-C", str(repo), "add", "-A")
    git("-C", str(repo), "commit", "-q", "-m", "chore: a")
    git("-C", str(repo), "tag", "base")
    git("-C", str(repo), "switch", "-q", "-c", "ours")
    (repo / "b.txt").write_text("b")
    git("-C", str(repo), "add", "-A")
    git("-C", str(repo), "commit", "-q", "-m", "chore: b")

    failed = backup.run(
        tmp_path / "backups",
        "2026-12-28",
        archive_command(data),
        {"fork": (repo, "base..ours"), "gone": (tmp_path / "missing", "--all")},
    )

    day = tmp_path / "backups" / "2026-12-28"
    assert sorted(p.name for p in day.iterdir()) == ["data.tar.gz", "fork.bundle"]
    assert failed == ["gone"]
    assert "refs/heads/ours" in git("bundle", "list-heads", str(day / "fork.bundle"))
    assert stat.S_IMODE(os.stat(day).st_mode) == 0o700
