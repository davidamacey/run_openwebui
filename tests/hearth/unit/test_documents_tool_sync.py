"""Hearth's documents tool is a copy of OpenPapers' Open WebUI tool; it may differ in layout only.

The two are compared as parsed code, so our formatter's line breaks do not count. The header's version number does not
count either: each repo numbers its own copy.
"""

import ast
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
COPY = ROOT / "hearth/webui/tools/hearth_documents.py"
PAPERS = Path(os.environ.get("HEARTH_OPENPAPERS_REPO", "/mnt/nvm/repos/OpenPapers"))
SOURCE = PAPERS / "integrations/openwebui/openpapers_tools.py"


def code(path: Path) -> list[str]:
    """One dump per top-level statement, so a failure names the statement that drifted."""
    text = re.sub(r"(?m)^version:.*$", "version:", path.read_text(), count=1)
    return [ast.dump(statement) for statement in ast.parse(text).body]


@pytest.mark.checkout
def test_the_documents_tool_matches_its_source():
    assert SOURCE.is_file(), (
        f"OpenPapers checkout not found at {PAPERS}; set HEARTH_OPENPAPERS_REPO"
    )
    assert code(COPY) == code(SOURCE), (
        f"copy {SOURCE} over {COPY.relative_to(ROOT)}, keep a higher version, and run ruff format"
    )
