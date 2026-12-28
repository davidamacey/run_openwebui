#!/usr/bin/python3
"""Back up Hearth: Open WebUI's data, and the branches that exist only on this server.

    scripts/hearth_backup.py            # nightly by systemd/hearth-backup.timer, by hand any time

Writes HEARTH_BACKUP_DIR/<date>/ (data.tar.gz, webui-fork.bundle, hearth.bundle) and keeps the last 14.
The model cache is left out; it is downloaded again. Databases are copied with SQLite's online backup API
(https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup), so Open WebUI keeps running.
The archive holds chats and saved connection keys: it is readable by its owner only.

The data files belong to the container's user, so `archive <dir>` runs inside the container, with this
file as its input. Standard library only.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path
from typing import BinaryIO

log = logging.getLogger("hearth_backup")

ROOT = Path(__file__).resolve().parent.parent if "__file__" in globals() else Path(".")
KEEP = 14
CONTAINER = "hearth-webui"
CONTAINER_DATA = "/app/backend/data"
DEFAULT_DIR = "/mnt/nas/appdata/hearth/backups/nightly"
SKIP_TOP = {"cache"}
DATABASES = (".db", ".sqlite3")
TIMEOUT_S = 1800
DATED = re.compile(r"\d{4}-\d{2}-\d{2}")


class BackupError(Exception):
    """A part of the backup could not be made or did not check out."""


def write_archive(data: Path, out: BinaryIO) -> None:
    """Stream `data` as a gzipped tar, with a consistent copy in place of each live database."""
    with (
        tarfile.open(fileobj=out, mode="w|gz") as tar,
        tempfile.TemporaryDirectory() as scratch,
    ):
        for path in sorted(data.rglob("*")):
            name = path.relative_to(data)
            if name.parts[0] in SKIP_TOP or path.name.endswith(("-wal", "-shm")):
                continue
            if path.suffix in DATABASES and path.is_file():
                copy = Path(scratch) / "copy.db"
                source = sqlite3.connect(path)
                target = sqlite3.connect(copy)
                try:
                    source.backup(target)
                finally:
                    target.close()
                    source.close()
                tar.add(copy, arcname=str(name))
                copy.unlink()
            else:
                tar.add(path, arcname=str(name), recursive=False)


def check_archive(archive: Path) -> None:
    """Read the whole archive back and run SQLite's integrity check on Open WebUI's database."""
    try:
        with tarfile.open(archive) as tar, tempfile.TemporaryDirectory() as scratch:
            tar.getmembers()
            tar.extract("webui.db", scratch, filter="data")
            db = sqlite3.connect(Path(scratch) / "webui.db")
            try:
                verdict = db.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                db.close()
    except (tarfile.TarError, KeyError, EOFError, OSError, sqlite3.Error) as err:
        raise BackupError(f"the archive does not read back: {err}") from err
    if verdict != "ok":
        raise BackupError(f"the database copy is damaged: {verdict}")


def save_data(command: list[str], folder: Path) -> Path:
    """Run `command`, which writes the archive to its output, and keep it only if it checks out."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / "data.tar.gz"
    partial = folder / "data.tar.gz.partial"
    try:
        with open(partial, "wb", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            script = Path(__file__).read_bytes()
            done = subprocess.run(
                command, input=script, stdout=out, timeout=TIMEOUT_S, check=False
            )
        if done.returncode != 0:
            raise BackupError(f"copying the data failed (exit {done.returncode})")
        check_archive(partial)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def save_bundle(repo: Path, revisions: str, target: Path) -> None:
    """A verified git bundle of `revisions`."""
    partial = target.with_name(target.name + ".partial")
    git = ["git", "-C", str(repo)]
    try:
        for command in (
            [*git, "bundle", "create", "--quiet", str(partial), revisions],
            [*git, "bundle", "verify", "--quiet", str(partial)],
        ):
            subprocess.run(command, check=True, capture_output=True, timeout=TIMEOUT_S)
        partial.chmod(0o600)
        partial.replace(target)
    except (subprocess.SubprocessError, OSError) as err:
        raise BackupError(f"bundling {repo.name} failed: {err}") from err
    finally:
        partial.unlink(missing_ok=True)


def prune(dest: Path, keep: int = KEEP) -> None:
    """Remove the oldest dated folders beyond `keep`. Anything else in `dest` is left alone."""
    days = sorted(p for p in dest.iterdir() if p.is_dir() and DATED.fullmatch(p.name))
    for old in days[:-keep]:
        shutil.rmtree(old)


def run(
    dest: Path, day: str, data_command: list[str], repos: dict[str, tuple[Path, str]]
) -> list[str]:
    """Back up each part on its own; return the names of the parts that failed."""
    folder = dest / day
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    failed = []
    try:
        save_data(data_command, folder)
    except (BackupError, subprocess.SubprocessError, OSError) as err:
        log.error("data: %s", err)
        failed.append("data")
    for name, (repo, revisions) in repos.items():
        try:
            save_bundle(repo, revisions, folder / f"{name}.bundle")
        except BackupError as err:
            log.error("%s: %s", name, err)
            failed.append(name)
    # A run with a failure never pushes out an older good copy.
    if not failed:
        prune(dest)
    return failed


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    if argv[:1] == ["archive"]:
        write_archive(Path(argv[1]), sys.stdout.buffer)
        return 0
    dest = Path(os.environ.get("HEARTH_BACKUP_DIR") or DEFAULT_DIR)
    webui = Path(os.environ.get("HEARTH_WEBUI_REPO") or ROOT.parent / "open-webui")
    command = [
        "docker",
        "exec",
        "-i",
        CONTAINER,
        "python3",
        "-",
        "archive",
        CONTAINER_DATA,
    ]
    failed = run(
        dest,
        date.today().isoformat(),
        command,
        {
            # Our commits only: restoring needs a clone of Open WebUI that has the v0.14.3 tag.
            "webui-fork": (webui, "v0.14.3..feat/media-gallery"),
            "hearth": (ROOT, "--all"),
        },
    )
    if failed:
        log.error("failed: %s", ", ".join(failed))
        return 1
    log.info("saved to %s", dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
