"""scripts/release/trivy_gate.sh and trivy_images.sh, with a fake trivy that records what it was given."""

from __future__ import annotations

import datetime as dt
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts/release/trivy_gate.sh"
IMAGES = ROOT / "scripts/release/trivy_images.sh"
DIGEST = "@sha256:" + "a" * 64
TODAY = dt.datetime.now(dt.UTC).date().isoformat()


@pytest.fixture
def scan(tmp_path):
    """Run a script with an allowlist of `lines`; return the process, the targets scanned and the ignore file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    targets, ignored = tmp_path / "targets", tmp_path / "ignored"
    fake = bin_dir / "trivy"
    # The last argument is the target. FINDINGS_IN makes the scan of a matching target report findings.
    fake.write_text(
        "#!/bin/bash\n"
        f'echo "${{@: -1}}" >> "{targets}"\n'
        'while [[ $# -gt 1 ]]; do [[ "$1" == --ignorefile ]] && '
        f'cat "$2" > "{ignored}"; shift; done\n'
        '[[ "$1" != *"${FINDINGS_IN:-no-such-image}"* ]]\n'
    )
    fake.chmod(0o755)
    allowlist = tmp_path / "allow.txt"

    def run(lines, *args, script=GATE, findings_in=""):
        allowlist.write_text("".join(f"{line}\n" for line in lines))
        done = subprocess.run(
            ["bash", str(script), "--allowlist", str(allowlist), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FINDINGS_IN": findings_in},
        )
        read = [
            p.read_text().splitlines() if p.exists() else [] for p in (targets, ignored)
        ]
        return done, *read

    run.allowlist = allowlist
    return run


def test_an_entry_with_a_future_expiry_reaches_trivy_with_its_date(scan):
    done, targets, ignored = scan(
        ["# a comment", "", "CVE-2026-1 exp:2999-01-01 # no fix yet"], "app:1"
    )
    assert done.returncode == 0, done.stderr
    assert targets == ["app:1"]
    assert ignored == ["CVE-2026-1 exp:2999-01-01"]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("CVE-2026-1 exp:2000-01-01 # no fix yet", "expired on 2000-01-01"),
        (f"CVE-2026-1 exp:{TODAY} # no fix yet", f"expired on {TODAY}"),
        ("CVE-2026-1 # no fix yet", "exp:YYYY-MM-DD"),
        ("CVE-2026-1 exp:2999-02-30 # no fix yet", "not a date"),
        ("CVE-2026-1 exp:2999-01-01", "exp:YYYY-MM-DD # reason"),
    ],
    ids=["expired", "expires-today", "no-date", "impossible-date", "no-reason"],
)
def test_a_bad_entry_stops_the_gate_and_names_the_line(scan, entry, message):
    done, targets, _ = scan(["# header", entry], "app:1")
    assert done.returncode == 2, done.stderr
    assert f"{scan.allowlist}:2:" in done.stderr and message in done.stderr
    assert targets == [], "nothing is scanned with a list that cannot be trusted"


@pytest.fixture
def compose(tmp_path):
    def write(*images):
        path = tmp_path / "compose.yaml"
        services = "".join(f"  s{n}:\n    image: {i}\n" for n, i in enumerate(images))
        path.write_text(f"services:\n{services}")
        return str(path)

    return write


def test_every_pinned_image_is_scanned_even_after_one_has_findings(scan, compose):
    images = [f"one:v1{DIGEST}", f"org/two:v2{DIGEST}", f"three:v3{DIGEST}"]
    done, targets, _ = scan([], compose(*images), script=IMAGES, findings_in="one:v1")
    assert done.returncode == 1, done.stderr
    assert targets == images


@pytest.mark.parametrize(
    "images",
    [[], ["one:v1"], [f"one:v1{DIGEST}", "${IMAGE}"]],
    ids=["none", "unpinned", "variable"],
)
def test_a_compose_file_that_cannot_be_scanned_in_full_is_refused(
    scan, compose, images
):
    done, targets, _ = scan([], compose(*images), script=IMAGES)
    assert done.returncode == 2 and "trivy_images:" in done.stderr
    assert targets == []


def test_an_expired_entry_fails_the_whole_image_scan(scan, compose):
    done, targets, _ = scan(
        ["CVE-2026-1 exp:2000-01-01 # no fix yet"],
        compose(f"one:v1{DIGEST}"),
        script=IMAGES,
    )
    assert done.returncode == 2 and targets == []
