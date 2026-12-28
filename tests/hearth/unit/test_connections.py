"""GET /v1/hearth/connections: one health row per service or app the Hearth tools depend on."""

from __future__ import annotations

import asyncio
import copy
import json
import time

import httpx
import pytest
import respx
import yaml
from conftest import API_KEY, AUTH, REGISTRY, ROOT
from fastapi.testclient import TestClient
from hearth_gateway.app import create_app
from hearth_gateway.registry import RegistryError, load_registry, validate
from hearth_gateway.settings import Settings

TOOLS = {
    "hearth_switchboard",
    "hearth_conversation",
    "hearth_recordings",
    "hearth_photos",
    "hearth_transcripts",
    "hearth_camera",
    "hearth_opensuite",
    "hearth_documents",
    "hearth_sounds",
}


def _conn(name: str, **extra) -> dict:
    return {
        "id": name,
        "name": f"Service {name}",
        "kind": "service",
        "health_url": f"http://svc-{name}.internal:9000/private/health",
        "used_by": ["hearth_switchboard"],
        **extra,
    }


def _stack(stack: Settings, tmp_path, connections: list[dict], **override) -> Settings:
    data = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    data["connections"] = connections
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return Settings(**{**stack.__dict__, "registry_path": path, **override})


def _url(name: str) -> str:
    return f"http://svc-{name}.internal:9000/private/health"


def test_requires_the_api_key(stack):
    with TestClient(create_app(stack)) as client:
        assert client.get("/v1/hearth/connections").status_code == 401
        assert (
            client.get(
                "/v1/hearth/connections", headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )


def test_every_state(stack, tmp_path):
    conns = [
        _conn("ok"),
        _conn("boom"),
        _conn("gate"),
        _conn("gate-ok", expect_auth=True),
        _conn("off"),
        _conn("nodns"),
        _conn("hang"),
        _conn("slow"),
    ]
    settings = _stack(
        stack, tmp_path, conns, connection_timeout_s=0.3, connection_slow_s=0.05
    )

    async def hang(request):
        await asyncio.sleep(3600)

    async def slow(request):
        await asyncio.sleep(0.15)
        return httpx.Response(200)

    with respx.mock, TestClient(create_app(settings)) as client:
        respx.get(_url("ok")).respond(200)
        respx.get(_url("boom")).respond(500, text="secret traceback body")
        respx.get(_url("gate")).respond(401)
        respx.get(_url("gate-ok")).respond(403)
        respx.get(_url("off")).mock(side_effect=httpx.ConnectError("refused"))
        respx.get(_url("nodns")).mock(side_effect=httpx.ConnectError("no name"))
        respx.get(_url("hang")).mock(side_effect=hang)
        respx.get(_url("slow")).mock(side_effect=slow)
        resp = client.get("/v1/hearth/connections", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["checked_at"].endswith("Z")
    rows = {c["id"]: c for c in body["connections"]}
    assert {k: rows[k]["state"] for k in rows} == {
        "ok": "up",
        "boom": "degraded",
        "gate": "degraded",
        "gate-ok": "up",
        "off": "not_running",
        "nodns": "not_running",
        "hang": "down",
        "slow": "degraded",
    }
    assert rows["gate"]["detail"] == "Answered, but asked for a sign-in."
    assert rows["gate-ok"]["detail"] == "Reachable; sign-in is checked by the tool."
    assert rows["off"]["detail"] == "Not running right now."
    assert rows["ok"]["detail"] is None
    assert isinstance(rows["ok"]["latency_ms"], int)
    assert rows["off"]["latency_ms"] is None
    assert rows["ok"]["kind"] == "service"
    assert rows["ok"]["used_by"] == ["hearth_switchboard"]


def test_probes_run_together_and_never_leak(stack, tmp_path):
    names = [f"s{i}" for i in range(6)]
    settings = _stack(stack, tmp_path, [_conn(n) for n in names])

    async def slow(request):
        await asyncio.sleep(0.3)
        return httpx.Response(200, text="body-with-secret-token")

    with respx.mock, TestClient(create_app(settings)) as client:
        for n in names:
            respx.get(_url(n)).mock(side_effect=slow)
        started = time.monotonic()
        resp = client.get("/v1/hearth/connections", headers=AUTH)
        elapsed = time.monotonic() - started
    assert elapsed < 0.3 * len(names) / 2
    text = resp.text
    for bad in ("http", "svc-", ".internal", "private", "secret", API_KEY):
        assert bad not in text


def test_result_is_cached_for_a_while(stack, tmp_path):
    settings = _stack(stack, tmp_path, [_conn("a")], connections_cache_s=60.0)
    with respx.mock, TestClient(create_app(settings)) as client:
        route = respx.get(_url("a")).respond(200)
        first = client.get("/v1/hearth/connections", headers=AUTH).json()
        second = client.get("/v1/hearth/connections", headers=AUTH).json()
        assert route.call_count == 1
        assert first == second

    uncached = _stack(stack, tmp_path, [_conn("a")], connections_cache_s=0.0)
    with respx.mock, TestClient(create_app(uncached)) as client:
        route = respx.get(_url("a")).respond(200)
        client.get("/v1/hearth/connections", headers=AUTH)
        client.get("/v1/hearth/connections", headers=AUTH)
        assert route.call_count == 2


def test_a_broken_answer_in_a_probe_becomes_down(stack, tmp_path):
    settings = _stack(stack, tmp_path, [_conn("a"), _conn("b")])
    with respx.mock, TestClient(create_app(settings)) as client:
        respx.get(_url("a")).mock(side_effect=httpx.ReadError("reset"))
        respx.get(_url("b")).respond(200)
        rows = client.get("/v1/hearth/connections", headers=AUTH).json()["connections"]
    assert [r["state"] for r in rows] == ["down", "up"]


def test_the_registry_lists_every_tool_dependency():
    data = load_registry(REGISTRY)
    rows = {c["id"]: c for c in data["connections"]}
    assert {
        "glimmer",
        "docling",
        "tika",
        "model-controller",
        "hearth-gateway",
        "openspeakers",
        "openaudio",
        "opensoundroom",
        "opentranscribe",
        "openprocessor",
    } <= set(rows)
    used = {t for c in rows.values() for t in c["used_by"]}
    assert used == TOOLS
    assert {p.stem for p in (ROOT / "hearth/webui/tools").glob("hearth_*.py")} == TOOLS
    assert rows["opentranscribe"]["kind"] == rows["openprocessor"]["kind"] == "app"
    assert all(c["health_url"].startswith("http://") for c in rows.values())


def test_schema_accepts_the_section_and_rejects_bad_ones():
    data = load_registry(REGISTRY)
    validate(data)
    for mutate in (
        lambda c: c.pop("health_url"),
        lambda c: c.update(kind="cloud"),
        lambda c: c.update(extra=1),
        lambda c: c.update(used_by=["Not A Tool"]),
        lambda c: c.update(expect_auth="yes"),
    ):
        bad = copy.deepcopy(data)
        mutate(bad["connections"][0])
        with pytest.raises(RegistryError):
            validate(bad)
    dup = copy.deepcopy(data)
    dup["connections"].append(copy.deepcopy(dup["connections"][0]))
    with pytest.raises(RegistryError, match="duplicate"):
        validate(dup)
    json.dumps(data)


def test_opentranscribe_is_checked_on_the_one_health_route_its_forwarder_passes():
    """Over OpenTranscribe's app network only /api/ and /health/ready answer (its machine-callers guide)."""
    registry = yaml.safe_load((ROOT / "hearth/registry.yaml").read_text())
    urls = {c["id"]: c["health_url"] for c in registry["connections"]}
    assert urls["opentranscribe"] == "http://opentranscribe-api:8080/health/ready"
