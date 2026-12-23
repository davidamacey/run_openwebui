"""scripts/hearth_configure.py: the Hearth Build machine (admin only) and tool permissions, against Open WebUI's API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_configure import CLONE, clone_fields, hc, make_client

ROOT = Path(__file__).resolve().parents[3]
ENV = {"HEARTH_BUILD_KEY": "build-secret-789"}
MACHINES = ("GET", "/api/v1/configs/machines")
CHATS = ("GET", "/api/v1/chats/config")
FOREIGN = {"id": "my-laptop", "name": "mine", "url": "http://laptop:8000", "key": "k"}
CHAT_CONFIG = {
    "ENABLE_CONTEXT_COMPACTION": True,
    "CONTEXT_COMPACTION_PROMPT_TEMPLATE": "t",
    "ENABLE_TOOL_PERMISSIONS": False,
    "TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY": "judge-secret",
}


def routes(machines=None, verify=None) -> dict:
    return {
        MACHINES: {"MACHINE_CONNECTIONS": machines or []},
        ("POST", "/api/v1/configs/machines"): {},
        CHATS: CHAT_CONFIG,
        ("POST", "/api/v1/chats/config"): {},
        ("POST", "/api/v1/configs/machines/verify"): verify or {"status": True},
    }


def apply(env=ENV, dry_run=False, **kwargs):
    client, calls = make_client(routes(**kwargs))
    hc.Applier(client, ROOT, env, dry_run=dry_run).machine()
    return {(m, p): body for m, p, body in calls}, calls


@pytest.mark.checkout
def test_the_machine_is_registered_for_admins_only_with_its_own_key():
    sent, _ = apply()
    (connection,) = sent[("POST", "/api/v1/configs/machines")]["MACHINE_CONNECTIONS"]
    assert connection["id"] == "hearth-build"
    assert connection["url"] == "http://hearth-build:8000"
    assert (connection["auth_type"], connection["key"]) == (
        "bearer",
        "build-secret-789",
    )
    # no grants means admins only (utils/access_control has_connection_access)
    assert connection["config"]["access_grants"] == []
    # the agent gets no tunnel into Open WebUI and none of the chat's connectors
    assert connection["config"]["open_webui_access"] is False
    assert set(connection) <= clone_fields("routers/configs.py", "MachineConnection")


def test_other_machines_are_kept_and_a_rerun_changes_nothing():
    old = {"id": "hearth-build", "url": "http://old:1"}
    sent, _ = apply(machines=[FOREIGN, old])
    once = sent[("POST", "/api/v1/configs/machines")]["MACHINE_CONNECTIONS"]
    assert [c["id"] for c in once] == ["my-laptop", "hearth-build"]
    assert once[0] == FOREIGN
    again, _ = apply(machines=once)
    assert again[("POST", "/api/v1/configs/machines")]["MACHINE_CONNECTIONS"] == once


@pytest.mark.checkout
def test_tool_permissions_are_switched_on_and_the_other_settings_kept():
    sent, _ = apply()
    body = sent[("POST", "/api/v1/chats/config")]
    assert body == {**CHAT_CONFIG, "ENABLE_TOOL_PERMISSIONS": True}
    assert set(body) <= clone_fields("routers/chats.py", "ChatConfigForm")


def test_without_the_key_nothing_is_touched(caplog):
    _, calls = apply(env={})
    assert calls == []
    assert "HEARTH_BUILD_KEY" in caplog.text


def test_dry_run_shows_no_secret_and_writes_nothing(caplog):
    with caplog.at_level("INFO", logger="hearth_configure"):
        _, calls = apply(dry_run=True, machines=[FOREIGN])
    assert {m for m, _, _ in calls} == {"GET"}
    assert "hearth-build" in caplog.text
    for secret in ("build-secret-789", "judge-secret"):
        assert secret not in caplog.text


def test_a_sandbox_that_is_down_is_reported_but_the_settings_are_saved(caplog):
    sent, _ = apply(verify=400)
    assert ("POST", "/api/v1/chats/config") in sent
    assert "not reachable" in caplog.text


@pytest.mark.checkout
def test_the_routes_and_the_config_key_exist_in_open_webui():
    configs = (CLONE / "backend/open_webui/routers/configs.py").read_text()
    for route in ("'/machines'", "'/machines/verify'"):
        assert f"@router.post({route}" in configs
    chats = (CLONE / "backend/open_webui/routers/chats.py").read_text()
    assert "@router.post('/config'" in chats
    tunnel = (CLONE / "backend/open_webui/utils/machines/tunnel.py").read_text()
    assert "open_webui_access" in tunnel


def test_machine_is_a_step_of_a_full_run():
    assert "machine" in hc.STEPS
    assert "HEARTH_BUILD_KEY" in hc.SECRET_ENV


def test_hearth_code_points_to_the_machine_that_can_build():
    preset = json.loads((ROOT / "hearth/webui/models/hearth-code.json").read_text())
    system = preset["params"]["system"]
    for needed in ("Hearth Build", "admin", "cannot run"):
        assert needed in system
    assert "Hearth Build" in preset["meta"]["description"]
    cards = preset["meta"]["suggestion_prompts"]
    assert any("Build" in card["title"][0] for card in cards)
    assert len(system.split()) < 250
