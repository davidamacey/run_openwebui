"""scripts/make_labboard_repo.sh: bake-off agents build without web search (docs/BAKEOFF.md), unlike daily use."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from opencode_rules import load_jsonc, policy

ROOT = Path(__file__).resolve().parents[3]


# The script copies the standards from the claude-setup checkout, which CI does not have.
@pytest.mark.checkout
def test_the_bakeoff_repo_gets_the_config_with_web_search_off(tmp_path):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "LABBOARD_ROOT": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
    }
    subprocess.run(
        [
            "bash",
            str(ROOT / "scripts/make_labboard_repo.sh"),
            "t1",
            "qwen4/qwen4-35b-a3b-int4",
        ],
        check=True,
        capture_output=True,
        env=env,
    )

    config = load_jsonc(tmp_path / "labboard2-t1/opencode.jsonc")

    assert config["model"] == "qwen4/qwen4-35b-a3b-int4"
    assert config["websearch"] is False
    assert policy(config, "websearch.use", "exa") == "deny"
