"""Unit tests for the Hearth OpenSuite tool against a fake OpenSuite API (a loopback aiohttp server)."""

import asyncio
import importlib.util
from pathlib import Path

from aiohttp import web
from test_switchboard_tool import Gateway

TOOL_PATH = (
    Path(__file__).resolve().parents[3] / "hearth/webui/tools/hearth_opensuite.py"
)
TOKEN = "suite-token-123"


def load_tool_module():
    spec = importlib.util.spec_from_file_location("hearth_opensuite", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def scenario(routes, call):
    """Run `call(tool)` against a fake OpenSuite; return (result, fake)."""

    async def go():
        async with Gateway(routes) as fake:
            tool = load_tool_module().Tools()
            tool.valves.api_url = fake.url
            tool.valves.token = TOKEN
            return await call(tool), fake

    return asyncio.run(go())


def test_list_apps_sends_the_tool_token():
    """Behind the home gate the app list is not open."""
    page = {
        "groups": [{"apps": [{"id": "openaudio", "name": "Audio", "status": "up"}]}]
    }
    text, fake = scenario({("GET", "/v1/apps"): (200, page)}, lambda t: t.list_apps())
    assert fake.requests == [("GET", "/v1/apps", f"Bearer {TOKEN}")]
    assert "Audio is up." in text and TOKEN not in text


def test_search_can_be_limited_to_the_ring_detector():
    asked = []

    async def search(request):
        asked.append(dict(request.query))
        return web.json_response({"moments": [], "partial": ["ring-detector"]})

    text, _ = scenario(
        {("GET", "/v1/search"): search},
        lambda t: t.search_archive("the postman", app="ring-detector"),
    )
    assert [query["app"] for query in asked] == ["ring-detector"]
    assert "Ring Detector did not answer" in text
