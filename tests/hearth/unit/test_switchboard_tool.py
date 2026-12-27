"""Unit tests for the Hearth switchboard workspace tool.

The gateway is a tiny aiohttp server on loopback (aioresponses 0.7.9 does not work with the
pinned aiohttp 3.14.5: ClientResponse needs a stream_writer).
"""

import asyncio
import base64
import importlib.util
import inspect
import json
import sys
import types
from pathlib import Path

import pytest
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
            "capabilities": ["photoreal", "text-in-image"],
            "summary": "Sharp images with readable text.",
            "best_for": "Posters, cards and photo-like pictures.",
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
            "id": "kokoro-tts",
            "name": "Kokoro Voice",
            "kind": "speech",
            "capabilities": ["voice-cloning", "multilingual", "low-latency"],
            "summary": "A small fast voice model.",
            "best_for": "Quick spoken answers and cloned family voices.",
            "state": "stopped",
            "gpu": 1,
            "expected_load_s": 20,
            "busy": False,
            "available": True,
            "reason": None,
        },
        {
            "id": "muse-glimmer-gptq",
            "name": "Glimmer",
            "kind": "chat",
            "capabilities": ["vision"],
            "summary": "The chat model.",
            "best_for": "Everyday questions and code.",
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


# What the chat is sent for the file FakeStore says it saved.
SHOWN = {
    "type": "audio",
    "id": "file-1",
    "url": "/api/v1/files/file-1/content",
    "name": "speech.mp3",
    "content_type": "audio/mpeg",
}


class FakeMessageFiles:
    """Stands in for the chat record a shown file is added to: nothing is saved, so only the new files come back."""

    async def __call__(self, meta, files):
        return None


class Emitter:
    def __init__(self):
        self.events = []

    def files(self):
        """The file lists sent to the chat, one per event."""
        return [
            e["data"]["files"] for e in self.events if e["type"] == "chat:message:files"
        ]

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
        app = web.Application(client_max_size=16 * 1024 * 1024)
        app.router.add_route("*", "/{tail:.*}", self._handle)
        self.server = TestServer(app)
        await self.server.start_server()
        return self

    async def __aexit__(self, *exc):
        await self.server.close()

    @property
    def url(self):
        return str(self.server.make_url("")).rstrip("/")


class FakeStore:
    """Stands in for Open WebUI's upload_image(): records what would be stored."""

    def __init__(self):
        self.calls = []
        self.fail = False

    async def __call__(self, request, user, audio, metadata, **kind):
        if self.fail:
            raise OSError("disk full")
        self.calls.append(
            {"user": user, "audio": audio, "metadata": metadata, "kind": kind}
        )
        return {
            "id": "file-1",
            "url": "/api/v1/files/file-1/content",
            "name": "speech.mp3",
            "content_type": "audio/mpeg",
        }


def make_tool(gateway, key=SECRET):
    tool = load_tool_module().Tools()
    tool.valves.gateway_url = gateway.url
    tool.valves.speech_url = gateway.url
    tool.valves.api_key = key
    tool.valves.timeout_s = 1
    tool.valves.speech_timeout_s = 1
    tool._store_audio = FakeStore()
    tool._add_to_message = FakeMessageFiles()
    return tool


def scenario(routes, call, key=SECRET):
    """Run `call(tool)` against a fake gateway; return (result, gateway)."""

    async def go():
        async with Gateway(routes) as gw:
            tool = make_tool(gw, key)
            gw.store = tool._store_audio
            return await call(tool), gw

    return asyncio.run(go())


STATUS = ("GET", "/v1/hearth/status")


def test_list_formats_one_line_per_creative_model():
    text, _ = scenario({STATUS: (200, FEED)}, lambda t: t.list_creative_models())
    lines = text.strip().splitlines()
    assert len(lines) == 4  # the chat model is not listed
    assert (
        "FLUX.3 Image Klein" in lines[0] and "ready" in lines[0] and "GPU 0" in lines[0]
    )
    assert "unavailable" in lines[1] and "needs the second GPU" in lines[1]
    assert "LTX 2.5 Distilled" in lines[2] and "off" in lines[2]
    assert "Kokoro Voice (speech)" in lines[3]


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


def test_public_methods_are_exactly_the_documented_tools():
    module = load_tool_module()
    public = sorted(
        n
        for n in dir(module.Tools)
        if not n.startswith("_")
        and inspect.iscoroutinefunction(getattr(module.Tools, n))
    )
    assert public == [
        "clone_voice",
        "generate_speech",
        "list_creative_models",
        "list_models",
        "list_voices",
        "turn_off_model",
        "turn_on_model",
    ]


def test_turn_on_speech_word_resolves_to_speech_model():
    routes = {
        STATUS: (200, FEED),
        ("POST", "/v1/hearth/models/kokoro-tts/load"): (202, {}),
    }
    text, gw = scenario(routes, lambda t: t.turn_on_model("speech"))
    assert "Kokoro Voice" in text
    assert gw.requests[-1][:2] == ("POST", "/v1/hearth/models/kokoro-tts/load")


SPEECH = ("POST", "/v1/audio/speech")
AUDIO = b"ID3fake-mp3-bytes"


def speech_route(seen):
    async def handler(request):
        seen.append((await request.json(), request.headers.get("Authorization")))
        return web.Response(body=AUDIO, content_type="audio/mpeg")

    return handler


def test_generate_speech_stores_a_file_and_shows_it_on_the_message():
    seen, emitter = [], Emitter()
    routes = {STATUS: (200, FEED), SPEECH: speech_route(seen)}
    result, gw = scenario(
        routes,
        lambda t: t.generate_speech(
            "Hello family",
            voice="af_heart",
            __user__={"id": "u1"},
            __chat_id__="chat-1",
            __message_id__="msg-1",
            __event_emitter__=emitter,
        ),
    )
    body, auth = seen[0]
    assert (
        body["model"] == "kokoro-tts"
        and body["input"] == "Hello family"
        and body["voice"] == "af_heart"
    )
    assert auth == f"Bearer {SECRET}"
    (stored,) = gw.store.calls
    assert stored["audio"] == AUDIO and stored["user"] == {"id": "u1"}
    assert stored["metadata"] == {
        "kind": "audio",
        "model": "kokoro-tts",
        "prompt": "Hello family",
        "voice": "af_heart",
        "chat_id": "chat-1",
        "message_id": "msg-1",
    }
    # No embed: an embed is sandboxed, sends no sign-in cookie and the file route refuses it.
    assert isinstance(result, str) and "speech.mp3" in result
    assert emitter.files() == [[SHOWN]]
    sent = result + json.dumps(emitter.events)
    assert base64.b64encode(AUDIO).decode() not in sent and SECRET not in sent
    emitter.assert_ends_done()


def chat_stub(monkeypatch, saved):
    """Stand-ins for Open WebUI's chat records; `saved` is the message's files, which the call extends."""
    calls = []

    class Chats:
        @staticmethod
        async def add_message_files_by_id_and_message_id(chat_id, message_id, files):
            calls.append((chat_id, message_id))
            saved.extend(files)
            return list(saved)

    chat_id = types.ModuleType("open_webui.utils.chat_id")
    chat_id.is_saved_chat_id = lambda value: bool(value) and value[:5] != "local"
    chats = types.ModuleType("open_webui.models.chats")
    chats.Chats = Chats
    modules = {"open_webui.models.chats": chats, "open_webui.utils.chat_id": chat_id}
    for name in ("open_webui", "open_webui.models", "open_webui.utils"):
        modules[name] = types.ModuleType(name)
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    return calls


def test_a_saved_chat_keeps_the_file_and_is_sent_every_file_of_the_message(
    monkeypatch,
):
    """The page replaces a saved message's files with what it is sent, so earlier ones must be in it."""
    earlier, emitter = {"type": "image", "url": "/picture"}, Emitter()
    calls = chat_stub(monkeypatch, [earlier])
    tool = load_tool_module().Tools()
    stored = {k: v for k, v in SHOWN.items() if k != "type"}
    meta = {"chat_id": "chat-1", "message_id": "msg-1"}
    asyncio.run(tool._show([stored], meta, emitter))
    assert calls == [("chat-1", "msg-1")]
    assert emitter.files() == [[earlier, SHOWN]]


@pytest.mark.parametrize("meta", [{}, {"chat_id": "local:s1", "message_id": "m"}])
def test_a_chat_that_is_not_saved_is_only_sent_the_new_files(monkeypatch, meta):
    emitter = Emitter()
    calls = chat_stub(monkeypatch, [])
    tool = load_tool_module().Tools()
    stored = {k: v for k, v in SHOWN.items() if k != "type"}
    asyncio.run(tool._show([stored], meta, emitter))
    assert calls == [] and emitter.files() == [[SHOWN]]


def test_generate_speech_takes_chat_ids_from_metadata_and_keeps_seconds_when_known():
    async def with_seconds(request):
        return web.Response(
            body=AUDIO, content_type="audio/mpeg", headers={"X-Audio-Seconds": "3.5"}
        )

    routes = {STATUS: (200, FEED), SPEECH: with_seconds}
    _, gw = scenario(
        routes,
        lambda t: t.generate_speech(
            "Hi", __metadata__={"chat_id": "c9", "message_id": "m9"}
        ),
    )
    meta = gw.store.calls[0]["metadata"]
    assert (
        meta["chat_id"] == "c9"
        and meta["message_id"] == "m9"
        and meta["seconds"] == 3.5
    )


def test_generate_speech_storage_failure_is_a_sentence_not_a_data_uri():
    seen = []
    routes = {STATUS: (200, FEED), SPEECH: speech_route(seen)}

    async def run(t):
        t._store_audio.fail = True
        return await t.generate_speech("Hi")

    text, _ = scenario(routes, run)
    assert (
        isinstance(text, str)
        and "could not save" in text.lower()
        and "disk full" not in text
    )


def test_generate_speech_uses_default_voice_and_named_model():
    seen = []
    routes = {STATUS: (200, FEED), SPEECH: speech_route(seen)}
    scenario(routes, lambda t: t.generate_speech("Hi", model="Kokoro Voice"))
    assert seen[0][0]["voice"] and seen[0][0]["model"] == "kokoro-tts"


def test_generate_speech_unavailable_model_gives_the_reason():
    feed = json.loads(json.dumps(FEED))
    speech = next(m for m in feed["models"] if m["kind"] == "speech")
    speech.update(available=False, state="unavailable", reason="the voice GPU is busy")
    emitter = Emitter()
    text, gw = scenario(
        {STATUS: (200, feed)},
        lambda t: t.generate_speech("Hi", __event_emitter__=emitter),
    )
    assert "the voice GPU is busy" in text
    assert all(path != "/v1/audio/speech" for _, path, _ in gw.requests)
    emitter.assert_ends_done()


def test_generate_speech_without_a_speech_model():
    feed = {"models": [m for m in FEED["models"] if m["kind"] != "speech"]}
    text, _ = scenario({STATUS: (200, feed)}, lambda t: t.generate_speech("Hi"))
    assert "no speech model" in text.lower()


def test_generate_speech_server_error_is_a_sentence():
    routes = {STATUS: (200, FEED), SPEECH: (503, {"detail": "boom"})}
    text, _ = scenario(routes, lambda t: t.generate_speech("Hi"))
    assert isinstance(text, str) and "voice" in text.lower() and "boom" not in text


def test_generate_speech_empty_text_does_not_call():
    text, gw = scenario({STATUS: (200, FEED)}, lambda t: t.generate_speech("   "))
    assert gw.requests == [] and "text" in text.lower()


def test_generate_speech_timeout_is_a_sentence():
    async def slow(_request):
        await asyncio.sleep(5)

    text, _ = scenario(
        {STATUS: (200, FEED), SPEECH: slow}, lambda t: t.generate_speech("Hi")
    )
    assert "not answering" in text


def test_generate_speech_missing_key_does_not_call():
    text, gw = scenario(
        {STATUS: (200, FEED)}, lambda t: t.generate_speech("Hi"), key=""
    )
    assert gw.requests == [] and "API key" in text


def test_generate_speech_unknown_model_lists_speech_models_with_state():
    text, gw = scenario(
        {STATUS: (200, FEED)}, lambda t: t.generate_speech("Hi", model="banana")
    )
    assert "banana" in text and "kokoro-tts" in text and "off" in text
    assert "flux" not in text.lower() and "ltx" not in text.lower()
    assert all(path != "/v1/audio/speech" for _, path, _ in gw.requests)


def test_generate_speech_refuses_an_image_model_by_name():
    text, gw = scenario(
        {STATUS: (200, FEED)},
        lambda t: t.generate_speech("Hi", model="flux-3-image-klein"),
    )
    assert "kokoro-tts" in text
    assert all(path != "/v1/audio/speech" for _, path, _ in gw.requests)


def test_list_models_shows_every_kind_with_pills_summary_and_best_for():
    text, _ = scenario({STATUS: (200, FEED)}, lambda t: t.list_models())
    lines = text.strip().splitlines()
    assert len(lines) == len(FEED["models"])
    klein = next(line for line in lines if "flux-3-image-klein" in line)
    assert "photoreal" in klein and "text-in-image" in klein
    assert "Sharp images with readable text." in klein and "Posters, cards" in klein
    assert any("Glimmer" in line and "chat" in line for line in lines)
    assert any("needs the second GPU" in line for line in lines)


def test_list_models_filters_by_kind_and_rejects_unknown_kind():
    text, _ = scenario({STATUS: (200, FEED)}, lambda t: t.list_models(kind="speech"))
    assert text.count("\n") == 0 and "kokoro-tts" in text
    text, _ = scenario({STATUS: (200, FEED)}, lambda t: t.list_models(kind="banana"))
    assert "banana" in text and "speech" in text


def test_list_models_tolerates_a_feed_without_pills():
    feed = {
        "models": [
            {
                "id": "x",
                "name": "X",
                "kind": "image",
                "state": "ready",
                "available": True,
                "gpu": 0,
            }
        ]
    }
    text, _ = scenario({STATUS: (200, feed)}, lambda t: t.list_models())
    assert "X" in text and "None" not in text


VOICES = ("GET", "/v1/audio/voices")
PROFILES = ("GET", "/api/voices")
VOICE_LIST = {
    "voices": [{"id": "alloy", "name": "alloy"}, {"id": "0b1c", "name": "Grandpa"}]
}
PROFILE_LIST = {
    "voices": [
        {
            "id": "0b1c",
            "name": "Grandpa",
            "model_id": "kokoro-tts",
            "reference_text_status": "manual",
        }
    ],
    "total": 1,
}


def test_list_voices_marks_cloned_voices():
    routes = {VOICES: (200, VOICE_LIST), PROFILES: (200, PROFILE_LIST)}
    text, gw = scenario(routes, lambda t: t.list_voices())
    assert "alloy" in text and "Grandpa (cloned" in text
    assert gw.requests[0][2] == f"Bearer {SECRET}"
    assert SECRET not in text


def test_list_voices_works_when_only_the_openai_route_exists():
    routes = {VOICES: (200, VOICE_LIST)}
    text, _ = scenario(routes, lambda t: t.list_voices())
    assert "alloy" in text and "Grandpa" in text


def test_list_voices_service_down_is_a_sentence():
    text, _ = scenario({VOICES: (503, {})}, lambda t: t.list_voices())
    assert "voice" in text.lower() and "try again" in text.lower()


def test_generate_speech_unknown_voice_lists_voices():
    routes = {
        STATUS: (200, FEED),
        SPEECH: (400, {"detail": "Unknown voice"}),
        VOICES: (200, VOICE_LIST),
        PROFILES: (200, PROFILE_LIST),
    }
    text, _ = scenario(routes, lambda t: t.generate_speech("Hi", voice="nobody"))
    assert "nobody" in text and "Grandpa" in text


def cloning_feed():
    """A default voice model that cannot copy voices, and one that can."""
    feed = json.loads(json.dumps(FEED))
    plain = next(m for m in feed["models"] if m["kind"] == "speech")
    plain.update(capabilities=["low-latency"], state="ready")
    cloner = dict(plain, id="f5-tts", name="F5-TTS", state="stopped")
    cloner["capabilities"] = ["voice-cloning"]
    feed["models"].append(cloner)
    return feed


def saved_voice_routes(seen):
    return {
        STATUS: (200, cloning_feed()),
        SPEECH: speech_route(seen),
        PROFILES: (200, PROFILE_LIST),
    }


def test_generate_speech_with_a_saved_voice_picks_a_model_that_can_copy_voices():
    seen = []
    result, gw = scenario(
        saved_voice_routes(seen),
        lambda t: t.generate_speech("Hi", voice="grandpa"),
    )
    assert seen[0][0]["model"] == "f5-tts" and seen[0][0]["voice"] == "0b1c"
    assert gw.store.calls[0]["metadata"]["voice"] == "Grandpa"
    assert "F5-TTS" in result


def test_generate_speech_with_a_preset_voice_keeps_the_default_model():
    seen = []
    scenario(
        saved_voice_routes(seen), lambda t: t.generate_speech("Hi", voice="af_heart")
    )
    assert seen[0][0]["model"] == "kokoro-tts" and seen[0][0]["voice"] == "af_heart"


@pytest.mark.parametrize("said", ["Heart", "heart", "AF_HEART"])
def test_generate_speech_takes_a_preset_voice_by_its_friendly_name(said):
    seen = []
    presets = ("GET", "/api/voices/builtin/kokoro-tts")
    routes = saved_voice_routes(seen) | {
        presets: (200, [{"id": "af_heart", "name": "Heart"}])
    }
    _, gw = scenario(routes, lambda t: t.generate_speech("Hi", voice=said))
    assert seen[0][0]["voice"] == "af_heart"
    assert gw.store.calls[0]["metadata"]["voice"] == "Heart"


def test_generate_speech_refuses_a_saved_voice_on_a_model_that_cannot_copy_voices():
    seen = []
    text, _ = scenario(
        saved_voice_routes(seen),
        lambda t: t.generate_speech("Hi", voice="Grandpa", model="kokoro-tts"),
    )
    assert seen == [] and "Grandpa" in text and "saved voice" in text


def test_list_voices_shows_saved_voices_by_name_first():
    routes = {VOICES: (200, VOICE_LIST), PROFILES: (200, PROFILE_LIST)}
    text, _ = scenario(routes, lambda t: t.list_voices())
    assert text.splitlines()[0].startswith("Grandpa (cloned")
    assert "0b1c" not in text


CREATE = ("POST", "/api/voices")
FILES = [{"id": "f1", "type": "file", "name": "me.wav"}]


class FakeFiles:
    """Stands in for Open WebUI's file store: owned files by id -> (filename, content_type, bytes)."""

    def __init__(self, files):
        self.files = files

    async def __call__(self, file_id, chat_files, user, max_bytes=0):
        if file_id not in self.files or not any(
            f["id"] == file_id for f in chat_files or []
        ):
            return None
        return self.files[file_id]


def clone_call(tool, **kw):
    tool._read_chat_file = FakeFiles({"f1": ("me.wav", "audio/wav", b"RIFFdata")})
    kw.setdefault("__files__", FILES)
    kw.setdefault("__user__", {"id": "u1", "role": "user"})
    return tool.clone_voice(**kw)


def test_clone_voice_requires_the_consent_flag():
    text, gw = scenario(
        {STATUS: (200, FEED)}, lambda t: clone_call(t, name="Mum", file_id="f1")
    )
    assert "permission" in text.lower() and "own" in text.lower()
    assert all(method == "GET" for method, _, _ in gw.requests)


def test_clone_voice_posts_multipart_to_openspeakers():
    seen, emitter = {}, Emitter()

    async def create(request):
        form = await request.post()
        seen.update(
            {
                k: (v if isinstance(v, str) else (v.filename, v.file.read()))
                for k, v in form.items()
            }
        )
        seen["auth"] = request.headers.get("Authorization")
        return web.json_response(
            {"id": "0b1c", "name": form["name"], "model_id": form["model_id"]},
            status=201,
        )

    routes = {STATUS: (200, FEED), CREATE: create}
    text, _ = scenario(
        routes,
        lambda t: clone_call(
            t,
            name="Mum",
            file_id="f1",
            transcript="Hello there",
            confirmed_own_voice=True,
            __event_emitter__=emitter,
        ),
    )
    assert (
        seen["name"] == "Mum"
        and seen["model_id"] == "kokoro-tts"
        and seen["reference_text"] == "Hello there"
    )
    assert seen["reference_audio"] == ("me.wav", b"RIFFdata")
    assert seen["auth"] == f"Bearer {SECRET}"
    assert "Mum" in text and SECRET not in text
    emitter.assert_ends_done()


def test_clone_voice_picks_the_only_audio_file_when_no_id_given():
    async def create(request):
        return web.json_response({"id": "x"}, status=201)

    _text, gw = scenario(
        {STATUS: (200, FEED), CREATE: create},
        lambda t: clone_call(t, name="Mum", confirmed_own_voice=True),
    )
    assert ("POST", "/api/voices") == gw.requests[-1][:2]


def test_clone_voice_unknown_file_and_no_cloning_model():
    text, gw = scenario(
        {STATUS: (200, FEED)},
        lambda t: clone_call(t, name="Mum", file_id="zzz", confirmed_own_voice=True),
    )
    assert "upload" in text.lower()
    feed = json.loads(json.dumps(FEED))
    for m in feed["models"]:
        if m["kind"] == "speech":
            m["capabilities"] = []
    text, gw = scenario(
        {STATUS: (200, feed)},
        lambda t: clone_call(t, name="Mum", file_id="f1", confirmed_own_voice=True),
    )
    assert "cloning" in text.lower()
    assert all(method == "GET" for method, _, _ in gw.requests)


def test_clone_voice_service_errors_are_sentences():
    routes = {
        STATUS: (200, FEED),
        CREATE: (422, {"detail": "Unsupported audio type: text/plain"}),
    }
    text, _ = scenario(
        routes,
        lambda t: clone_call(t, name="Mum", file_id="f1", confirmed_own_voice=True),
    )
    assert "could not" in text.lower() and "Traceback" not in text


def test_clone_voice_docstring_carries_the_consent_line():
    doc = load_tool_module().Tools.clone_voice.__doc__.lower()
    assert "own voice" in doc and "permission" in doc


def test_list_models_and_turn_on_accept_transcription_models():
    feed = json.loads(json.dumps(FEED))
    feed["models"].append(
        {
            "id": "whisper-large",
            "name": "Whisper Large",
            "kind": "transcription",
            "state": "stopped",
            "gpu": 1,
            "available": True,
            "capabilities": ["multilingual"],
            "summary": "Speech to text.",
            "best_for": "Meeting notes.",
        }
    )
    routes = {
        STATUS: (200, feed),
        ("POST", "/v1/hearth/models/whisper-large/load"): (202, {}),
    }
    text, _ = scenario(routes, lambda t: t.list_models(kind="transcription"))
    assert (
        "Whisper Large" in text
        and "Meeting notes." in text
        and "\n" not in text.strip()
    )
    text, gw = scenario(routes, lambda t: t.turn_on_model("whisper-large"))
    assert "Whisper Large" in text and gw.requests[-1][1].endswith(
        "/whisper-large/load"
    )
    text, _ = scenario(routes, lambda t: t.list_models(kind="banana"))
    assert "transcription" in text


def test_the_creative_list_includes_the_music_and_sound_models():
    music = {
        "id": "a-music-model",
        "name": "A Music Model",
        "kind": "sound",
        "state": "stopped",
        "gpu": None,
        "available": True,
        "reason": None,
    }
    feed = {**FEED, "models": [*FEED["models"], music]}
    text, _ = scenario({STATUS: (200, feed)}, lambda t: t.list_creative_models())
    assert "A Music Model" in text
