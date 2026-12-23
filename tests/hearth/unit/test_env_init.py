"""scripts/hearth_env_init.sh, run for real in a temp folder: a fresh copy of .env.example ends up with no placeholder."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
OWN_SECRETS = (
    "WEBUI_SECRET_KEY",
    "WEBUI_ADMIN_PASSWORD",
    "HEARTH_API_KEY",
    "HEARTH_BUILD_KEY",
)
# What an .env copied from an earlier .env.example still holds.
OLD_PLACEHOLDERS = """\
HUGGING_TOKEN=your_huggingface_token_here
WEBUI_SECRET_KEY=your_secret_key_here
WEBUI_ADMIN_PASSWORD=change_me
HEARTH_API_KEY=change_me_random_key
HEARTH_BUILD_KEY=change_me_random_key
HEARTH_PORT=9000
"""


@pytest.fixture
def checkout(tmp_path: Path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/hearth_env_init.sh", tmp_path / "scripts")

    def init(env_text: str) -> tuple[dict[str, str], str]:
        (tmp_path / ".env").write_text(env_text)
        result = subprocess.run(
            ["bash", str(tmp_path / "scripts/hearth_env_init.sh"), "hearth.invalid"],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        lines = (tmp_path / ".env").read_text().splitlines()
        values = dict(x.split("=", 1) for x in lines if re.match(r"[A-Z0-9_]+=", x))
        return values, result.stdout

    return init


@pytest.mark.parametrize(
    "start",
    [(ROOT / ".env.example").read_text(), OLD_PLACEHOLDERS],
    ids=["example", "old-placeholders"],
)
def test_no_placeholder_is_left_and_owned_secrets_are_random(checkout, start):
    values, output = checkout(start)

    left = {k: v for k, v in values.items() if re.search(r"change_me|your_\w+_here", v)}
    assert left == {}
    for name in OWN_SECRETS:
        assert len(values[name]) >= 20, name
        assert values[name] not in output, name
    assert len({values[n] for n in OWN_SECRETS}) == len(OWN_SECRETS)
    # only the owner knows this one: it is asked for, never invented
    assert values["HUGGING_TOKEN"] == ""
    assert "fill in yourself: HUGGING_TOKEN" in output


def test_the_server_address_applies_to_a_fresh_copy_of_the_example(checkout):
    values, _ = checkout((ROOT / ".env.example").read_text())

    assert values["HEARTH_BIND_ADDR"] == "hearth.invalid"
    assert values["HEARTH_PUBLIC_URL"] == "http://hearth.invalid:8010"


def test_values_already_filled_in_are_kept(checkout):
    values, output = checkout(
        "HUGGING_TOKEN=mine\nHEARTH_API_KEY=keep-me\nHEARTH_PORT=9000\n"
    )

    assert (values["HEARTH_API_KEY"], values["HEARTH_PORT"]) == ("keep-me", "9000")
    assert values["HUGGING_TOKEN"] == "mine"
    assert "fill in yourself" not in output
