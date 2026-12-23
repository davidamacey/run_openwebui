"""scripts/hooks/public_repo_scan.py: escape sequences in source are not part of an address."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "public_repo_scan", ROOT / "scripts/hooks/public_repo_scan.py"
)
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)

AT = "@"  # the addresses are built here so this file passes the scan itself


@pytest.mark.parametrize(
    "line",
    [
        f'{{"m.py": "import router\\n{AT}router.get(1)\\n"}}',
        f'"x\\t{AT}celery_app.task(name=1)"',
    ],
)
def test_a_decorator_after_an_escape_is_not_an_address(tmp_path, line):
    source = tmp_path / "s.py"
    source.write_text(line + "\n")
    assert scan.main([str(source)]) == 0


@pytest.mark.parametrize("prefix", ["", "mail \\n", "to:\\t"])
def test_an_address_is_still_found_after_an_escape(tmp_path, capsys, prefix):
    source = tmp_path / "s.py"
    source.write_text(f"{prefix}someone{AT}real-domain.net\n")
    assert scan.main([str(source)]) == 1
    assert "e-mail address" in capsys.readouterr().out
