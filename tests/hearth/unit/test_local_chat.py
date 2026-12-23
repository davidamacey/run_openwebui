"""The local chat model (Glimmer) is off unless HEARTH_LOCAL_CHAT=1: not started, no GPU needed, not shown as broken."""

from __future__ import annotations

import json

import pytest
import respx
from conftest import AUTH, make_models_root
from fastapi.testclient import TestClient
from hearth_gateway.app import create_app
from hearth_gateway.registry import RegistryError, availability, validate
from hearth_gateway.render import render_all
from test_build_sandbox_script import checkout, compose_calls, executable

__all__ = ["checkout"]  # the fixture that runs scripts/hearth.sh with a fake docker

GLIMMER = "vllm-glimmer-gptq"
ON = {"HEARTH_LOCAL_CHAT": "1"}
BUSY_GPU = """#!/bin/sh
case "$*" in
    *query-compute-apps*) echo "GPU-aaaa, 999999999" ;;
    *) echo "GPU-aaaa" ;;
esac
"""


def started(checkout) -> list[str]:
    (up,) = compose_calls(checkout, "up")
    return up.split(" up ")[1].split()


@pytest.mark.parametrize(
    ("env", "wanted"),
    [({}, False), ({"HEARTH_LOCAL_CHAT": "0"}, False), (ON, True)],
    ids=["unset", "off", "on"],
)
def test_up_starts_glimmer_only_when_asked(checkout, env, wanted):
    result = checkout("up", **env)
    assert result.returncode == 0, result.stderr
    assert (GLIMMER in started(checkout)) is wanted
    assert "open-webui" in started(checkout)


def test_up_does_not_need_glimmers_card_while_glimmer_is_off(checkout):
    executable(checkout.repo.parent / "bin/nvidia-smi", BUSY_GPU)
    result = checkout("up")
    assert result.returncode == 0, result.stderr
    assert GLIMMER not in started(checkout)


def test_up_with_glimmer_still_refuses_a_busy_card(checkout):
    executable(checkout.repo.parent / "bin/nvidia-smi", BUSY_GPU)
    result = checkout("up", **ON)
    assert result.returncode != 0
    assert "is using GPU 0" in result.stderr


def test_down_stops_a_glimmer_that_was_started_before(checkout):
    assert checkout("render").returncode == 0
    assert checkout("down").returncode == 0
    (stop,) = compose_calls(checkout, "stop")
    assert GLIMMER in stop.split()


def test_render_on_its_own_reads_the_switch_from_env_file(hearth, tmp_path):
    result, _ = hearth("render", extra=["HEARTH_LOCAL_CHAT=1"])
    assert result.returncode == 0, result.stderr
    written = tmp_path / "repo/hearth/generated/availability.json"
    rows = {r["id"]: r for r in json.loads(written.read_text())}
    assert rows["muse-glimmer-gptq"]["available"] is True


def test_the_coding_sandbox_needs_the_local_model(checkout):
    result = checkout("build-sandbox", "up")
    assert result.returncode != 0
    assert "HEARTH_LOCAL_CHAT=1" in result.stderr
    assert checkout.calls() == []


@pytest.mark.parametrize(("env", "wanted"), [({}, False), (ON, True)])
def test_availability_follows_the_switch(registry, tmp_path, env, wanted):
    env = {"HEARTH_MODELS_ROOT": str(make_models_root(tmp_path, registry)), **env}
    rows = {a.id: a for a in availability(registry, "one-card", env)}
    glimmer = rows["muse-glimmer-gptq"]
    assert glimmer.available is wanted
    assert ("HEARTH_LOCAL_CHAT=1" in (glimmer.reason or "")) is not wanted
    assert rows["docling"].available


def test_a_switched_off_model_is_not_reported_as_broken(stack, registry, tmp_path):
    env = {"HEARTH_MODELS_ROOT": str(tmp_path / "models")}
    text = render_all(registry, "home", env)["availability.json"]
    (stack.generated_dir / "availability.json").write_text(text)
    with (
        respx.mock(assert_all_called=False) as router,
        TestClient(create_app(stack)) as client,
    ):
        router.route().respond(200, json={"running": [], "models": []})
        feed = client.get("/v1/hearth/status", headers=AUTH).json()
        rows = client.get("/v1/hearth/connections", headers=AUTH).json()["connections"]
    models = {m["id"]: m for m in feed["models"]}
    assert models["muse-glimmer-gptq"]["state"] == "unavailable"
    assert "glimmer" not in [r["id"] for r in rows]
    assert "docling" in [r["id"] for r in rows]


def test_the_glimmer_connection_is_listed_while_glimmer_is_on(stack):
    with (
        respx.mock(assert_all_called=False) as router,
        TestClient(create_app(stack)) as client,
    ):
        router.route().respond(200)
        rows = client.get("/v1/hearth/connections", headers=AUTH).json()["connections"]
    assert "glimmer" in [r["id"] for r in rows]


def test_a_connection_cannot_name_a_model_that_is_not_there(registry):
    registry["connections"][0]["model"] = "no-such-model"
    with pytest.raises(RegistryError, match="no-such-model"):
        validate(registry)
