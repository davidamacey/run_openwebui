"""Web search: the SearXNG service in compose/hearth.yaml, its settings file and the secret hearth.sh makes for it."""

from __future__ import annotations

import stat
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
SEARXNG = yaml.safe_load((ROOT / "compose/hearth.yaml").read_text())["services"][
    "searxng"
]
SETTINGS = yaml.safe_load((ROOT / "hearth/searxng/settings.yml").read_text())


def test_searxng_is_pinned_and_reached_only_over_hearths_network():
    assert "@sha256:" in SEARXNG["image"]
    assert "ports" not in SEARXNG and "network_mode" not in SEARXNG
    assert SEARXNG["networks"] == ["oi_net"]


def test_searxng_runs_locked_down():
    assert SEARXNG["user"] == "searxng"
    assert SEARXNG["read_only"] is True
    assert SEARXNG["cap_drop"] == ["ALL"]
    assert SEARXNG["security_opt"] == ["no-new-privileges:true"]
    assert SEARXNG["mem_limit"] and SEARXNG["pids_limit"] > 0
    assert SEARXNG["volumes"] == [
        "./hearth/searxng/settings.yml:/etc/searxng/settings.yml:ro"
    ]
    assert "SEARXNG_SECRET" not in yaml.safe_dump(SEARXNG)
    assert SEARXNG["env_file"] == [
        "${HEARTH_DATA:-/mnt/nas/apps/hearth}/searxng/secret.env"
    ]


def test_settings_are_strict_and_answer_open_webui_in_json():
    assert SETTINGS["search"]["safe_search"] == 2
    assert "json" in SETTINGS["search"]["formats"]
    assert SETTINGS["server"]["public_instance"] is False
    assert SETTINGS["server"]["limiter"] is False
    assert "secret_key" not in SETTINGS["server"]
    removed = set(SETTINGS["use_default_settings"]["engines"]["remove"])
    assert {"ahmia", "torch"} <= removed


def test_up_starts_searxng_with_a_private_secret_made_once(hearth, tmp_path):
    result, calls = hearth("up")
    assert result.returncode == 0, result.stderr
    (up,) = [c for c in calls if " up " in c]
    assert " searxng " in f"{up} "
    secret = tmp_path / "data/searxng/secret.env"
    first = secret.read_text()
    assert first.startswith("SEARXNG_SECRET=") and len(first.strip()) > 60
    assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    result, _ = hearth("up")
    assert result.returncode == 0, result.stderr
    assert secret.read_text() == first
