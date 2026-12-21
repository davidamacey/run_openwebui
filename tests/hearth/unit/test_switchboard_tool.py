"""Unit tests for the Hearth switchboard workspace tool.

The gateway is a tiny aiohttp server on loopback (aioresponses 0.7.9 does not work with the
pinned aiohttp 3.14.5: ClientResponse needs a stream_writer).
"""

import asyncio
import importlib.util
import inspect
import json
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer

TOOL_PATH = (
    Path(__file__).resolve().parents[3] / "hearth/webui/tools/hearth_switchboard.py"
)
SECRET = "sk-hearth-secret-123"

FEED = {
    "profile": "one-card",
    "models": [
        {
            "id": "flux-3-image-klein",
            "name": "FLUX.3 Image Klein",
            "kind": "image",
            "state": "ready",
            "gpu": 0,
            "expected_load_s": 150,
            "busy": False,
            "available": True,
            "reason": None,
        },
        {
            "id": "flux-2-dev",
            "name": "FLUX.2 dev",
            "kind": "image",
            "state": "unavailable",
            "gpu": None,
            "expected_load_s": None,
            "busy": False,
            "available": False,
            "reason": "needs the second GPU",
        },
        {
            "id": "ltx-2.5-distilled",
            "name": "LTX 2.5 Distilled",
            "kind": "video",
            "state": "stopped",
            "gpu": 0,
            "expected_load_s": 240,
            "busy": False,
            "available": True,
            "reason": None,
        },
        {
            "id": "muse-glimmer-gptq",
            "name": "Glimmer",
            "kind": "chat",
            "state": "ready",
            "gpu": 0,
            "available": True,
            "reason": None,
        },
    ],
}


def load_tool_module():
    spec = importlib.util.spec_from_file_location("hearth_switchboard", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Emitter:
    def __init__(self):
        self.events = []

    async def __call__(self, event):
        self.events.append(event)

    def assert_ends_done(self):
        statuses = [e for e in self.events if e["type"] == "status"]
        assert statuses, "no status event emitted"
        assert statuses[-1]["data"]["done"] is True
        assert all(not s["data"]["done"] for s in statuses[:-1])


class Gateway:
    """Fake gateway: records requests, answers from a route table {(method, path): handler or (status, payload)}."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    async def _handle(self, request):
        self.requests.append(
            (request.method, request.path, request.headers.get("Authorization"))
        )
        route = self.routes.get((request.method, request.path))
        if route is None:
            return web.json_response({}, status=404)
        if callable(route):
            return await route(request)
        status, payload = route
        return web.json_response(payload, status=status)

    async def __aenter__(self):
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._handle)
        self.server = TestServer(app)
        await self.server.start_server()
        return self

    async def __aexit__(self, *exc):
        await self.server.close()

    @property
    def url(self):
        return str(self.server.make_url("")).rstrip("/")


def make_tool(gateway, key=SECRET):
    tool = load_tool_module().Tools()
    tool.valves.gateway_url = gateway.url
    tool.valves.api_key = key
    tool.valves.timeout_s = 1
    return tool


def scenario(routes, call, key=SECRET):
    """Run `call(tool)` against a fake gateway; return (result, gateway)."""

    async def go():
        async with Gateway(routes) as gw:
            return await call(make_tool(gw, key)), gw

    return asyncio.run(go())


STATUS = ("GET", "/v1/hearth/status")


def test_list_formats_one_line_per_creative_model():
    text, _ = scenario({STATUS: (200, FEED)}, lambda t: t.list_creative_models())
    lines = text.strip().splitlines()
    assert len(lines) == 3  # the chat model is not listed
    assert (
        "FLUX.3 Image Klein" in lines[0] and "ready" in lines[0] and "GPU 0" in lines[0]
    )
    assert "unavailable" in lines[1] and "needs the second GPU" in lines[1]
    assert "LTX 2.5 Distilled" in lines[2] and "off" in lines[2]


def test_list_sends_bearer_key_and_never_returns_it():
    emitter = Emitter()
    text, gw = scenario(
        {STATUS: (200, FEED)},
        lambda t: t.list_creative_models(__event_emitter__=emitter),
    )
    assert gw.requests == [("GET", "/v1/hearth/status", f"Bearer {SECRET}")]
    assert SECRET not in text and SECRET not in json.dumps(emitter.events)


def test_turn_on_video_word_resolves_to_available_video_model():
    emitter = Emitter()
    routes = {
        STATUS: (200, FEED),
        ("POST", "/v1/hearth/models/ltx-2.5-distilled/load"): (202, {}),
    }
    text, gw = scenario(
        routes, lambda t: t.turn_on_model("video", __event_emitter__=emitter)
    )
    assert "LTX 2.5 Distilled" in text
    assert gw.requests[-1][:2] == ("POST", "/v1/hearth/models/ltx-2.5-distilled/load")
    emitter.assert_ends_done()
    assert any("240" in e["data"]["description"] for e in emitter.events)
    assert SECRET not in text + json.dumps(emitter.events)


def test_turn_on_by_display_name():
    routes = {
        STATUS: (200, FEED),
        ("POST", "/v1/hearth/models/flux-3-image-klein/load"): (202, {}),
    }
    registry = {**routes}
    feed = json.loads(json.dumps(FEED))
    feed["models"][0]["state"] = "stopped"
    registry[STATUS] = (200, feed)
    text, gw = scenario(registry, lambda t: t.turn_on_model("flux.3 image klein"))
    assert "FLUX.3 Image Klein" in text
    assert gw.requests[-1][1] == "/v1/hearth/models/flux-3-image-klein/load"


def test_turn_on_ready_model_does_not_post():
    text, gw = scenario({STATUS: (200, FEED)}, lambda t: t.turn_on_model("image"))
    assert "already ready" in text
    assert all(method == "GET" for method, _, _ in gw.requests)


def test_turn_on_unavailable_gives_the_reason():
    emitter = Emitter()
    text, _ = scenario(
        {STATUS: (200, FEED)},
        lambda t: t.turn_on_model("flux-2-dev", __event_emitter__=emitter),
    )
    assert "needs the second GPU" in text
    emitter.assert_ends_done()


def test_turn_on_unknown_model():
    text, _ = scenario({STATUS: (200, FEED)}, lambda t: t.turn_on_model("banana"))
    assert "banana" in text and "flux-3-image-klein" in text


def test_turn_off_409_says_video_still_being_made():
    routes = {
        STATUS: (200, FEED),
        ("POST", "/v1/hearth/models/ltx-2.5-distilled/unload"): (409, {}),
    }
    text, _ = scenario(routes, lambda t: t.turn_off_model("video"))
    assert "still making a video" in text


def test_turn_off_ok():
    routes = {
        STATUS: (200, FEED),
        ("POST", "/v1/hearth/models/flux-3-image-klein/unload"): (200, {}),
    }
    text, gw = scenario(routes, lambda t: t.turn_off_model("image"))
    assert "FLUX.3 Image Klein" in text
    assert gw.requests[-1][:2] == (
        "POST",
        "/v1/hearth/models/flux-3-image-klein/unload",
    )


def test_timeout_answers_a_sentence():
    async def slow(_request):
        await asyncio.sleep(5)

    text, _ = scenario({STATUS: slow}, lambda t: t.list_creative_models())
    assert "not answering" in text
    assert "Traceback" not in text


def test_missing_api_key_answers_without_calling():
    emitter = Emitter()
    text, gw = scenario(
        {STATUS: (200, FEED)},
        lambda t: t.turn_on_model("video", __event_emitter__=emitter),
        key="",
    )
    assert gw.requests == []
    assert "API key" in text
    emitter.assert_ends_done()


def test_unauthorised_answers_a_sentence_without_the_key():
    text, _ = scenario({STATUS: (401, {})}, lambda t: t.list_creative_models())
    assert "key" in text.lower()
    assert SECRET not in text


def test_public_methods_are_exactly_the_three_tools():
    module = load_tool_module()
    public = sorted(
        n
        for n in dir(module.Tools)
        if not n.startswith("_")
        and inspect.iscoroutinefunction(getattr(module.Tools, n))
    )
    assert public == ["list_creative_models", "turn_off_model", "turn_on_model"]
