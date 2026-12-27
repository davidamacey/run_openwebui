"""Unit tests for the Hearth music and sounds tool. The gateway is a tiny aiohttp server on loopback."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib.util
import inspect
import json
from pathlib import Path

import pytest
from aiohttp import web
from test_switchboard_tool import Emitter, Gateway, load_tool_module

TOOL_PATH = Path(__file__).resolve().parents[3] / "hearth/webui/tools/hearth_sounds.py"
KEY = "sk-hearth-secret-123"
JOB = "11111111-1111-7111-8111-111111111111"
OUT_A = "22222222-2222-4222-8222-222222222222"
OUT_B = "33333333-3333-4333-8333-333333333333"
MUSIC = "ace-step-1.5-xl-turbo"
EFFECTS = "moss-soundeffect-v2"
AUDIO = b"fLaC-loud-enough"
USER = {"id": "u1", "role": "user"}

OPERATIONS = {
    "operations": [
        {
            "id": "music",
            "ready": True,
            "reason": None,
            "models": [
                {
                    "id": MUSIC,
                    "name": "ACE-Step 1.5 XL turbo",
                    "default": True,
                    "ready": True,
                    "reason": None,
                    "limits": {
                        "min_seconds": 10.0,
                        "max_seconds": 600.0,
                        "max_count": 4,
                        "bpm": {"min": 30, "max": 300},
                        "accepts": ["bpm", "key", "lyrics", "seed"],
                    },
                }
            ],
        },
        {
            "id": "sound_effect",
            "ready": True,
            "reason": None,
            "models": [
                {
                    "id": EFFECTS,
                    "name": "MOSS-SoundEffect v2.0",
                    "default": True,
                    "ready": True,
                    "reason": None,
                    "limits": {
                        "min_seconds": 1.0,
                        "max_seconds": 30.0,
                        "max_count": 4,
                        "bpm": None,
                        "accepts": ["seed"],
                    },
                }
            ],
        },
    ]
}


def output(
    out_id=OUT_A, body=AUDIO, loudness=-14.0, seed=41, model=MUSIC, prompt="calm piano"
):
    return {
        "id": out_id,
        "asset": hashlib.sha256(body).hexdigest(),
        "url": f"/v1/sound/outputs/{out_id}",
        "media_type": "audio/flac",
        "bytes": len(body),
        "origin": {
            "type": "generated",
            "model": model,
            "revision": "d4a0b288",
            "licence": {"id": "MIT", "url": "https://x", "home_use_only": False},
            "prompt": prompt,
            "seed": seed,
            "asked": {"seconds": 30.0},
        },
        "measured": {
            "seconds": 30.0,
            "sample_rate": 48000,
            "channels": 2,
            "loudness_lufs": loudness,
            "peak_dbtp": -1.0,
        },
    }


def job(status="succeeded", outputs=(), operation="music", summary="", error=None):
    return {
        "job_id": JOB,
        "operation": operation,
        "status": status,
        "progress": 0.5,
        "summary": summary,
        "outputs": list(outputs),
        "error": error,
    }


class Sound:
    """Fake gateway side of /v1/sound: records submissions, walks a job through `states`, serves files."""

    def __init__(self, states=(), files=None, submit=None, operations=OPERATIONS):
        self.states = list(states)
        self.files = {OUT_A: AUDIO} if files is None else files
        self.submit_answer = submit
        self.operations = operations
        self.submitted = None
        self.headers = None
        self.polls = 0

    def routes(self):
        routes = {
            ("GET", "/v1/sound/operations"): (200, self.operations),
            ("POST", "/v1/sound/jobs"): self.submit,
            ("GET", f"/v1/sound/jobs/{JOB}"): self.poll,
        }
        for out_id, body in self.files.items():
            routes[("GET", f"/v1/sound/outputs/{out_id}")] = self.download(body)
        return routes

    async def submit(self, request):
        self.submitted = await request.json()
        self.headers = dict(request.headers)
        if self.submit_answer:
            status, body = self.submit_answer
            return web.json_response(body, status=status)
        return web.json_response(
            {"job_id": JOB, "status": "queued", "poll": f"/v1/sound/jobs/{JOB}"},
            status=202,
        )

    async def poll(self, request):
        self.polls += 1
        return web.json_response(self.states[min(self.polls, len(self.states)) - 1])

    def download(self, body):
        async def handler(request):
            return web.Response(body=body, content_type="audio/flac")

        return handler


class Store:
    def __init__(self):
        self.calls = []
        self.fail = False

    async def __call__(self, request, user, audio, metadata, **kind):
        if self.fail:
            raise OSError("disk full")
        self.calls.append(
            {"user": user, "audio": audio, "metadata": metadata, "kind": kind}
        )
        n = len(self.calls)
        return {
            "id": f"file-{n}",
            "url": f"/api/v1/files/file-{n}/content",
            "name": kind["name"] + ".flac",
            "content_type": kind["content_type"],
        }


def load_sounds_module():
    spec = importlib.util.spec_from_file_location("hearth_sounds", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MessageFiles:
    """Stands in for the chat record a sound is added to, and keeps what it was given."""

    def __init__(self):
        self.added = []

    async def __call__(self, meta, files):
        self.added.append((meta, files))


def run(sound, call, **valves):
    """Run `call(tool)` against a fake gateway; return (answer, tool, gateway)."""

    async def go():
        async with Gateway(sound.routes()) as gw:
            tool = load_sounds_module().Tools()
            tool.valves.sound_url = f"{gw.url}/v1/sound"
            tool.valves.sound_key = KEY
            tool.valves.web_url = "https://hearth.example:5773"
            tool.valves.poll_s = 0.01
            tool.valves.inline_wait_seconds = 5
            for name, value in valves.items():
                setattr(tool.valves, name, value)
            tool._store_audio = Store()
            tool._add_to_message = MessageFiles()
            return await call(tool), tool, gw

    return asyncio.run(go())


def ctx(**kw):
    kw.setdefault("__user__", USER)
    kw.setdefault("__chat_id__", "chat-1")
    kw.setdefault("__message_id__", "msg-1")
    return kw


def done(**kw):
    return Sound([job("running"), job(outputs=[output()])], **kw)


def test_make_music_sends_only_what_was_asked_with_the_hearth_key():
    sound = done()
    run(sound, lambda t: t.make_music("calm piano", seconds=60, bpm=80, **ctx()))
    assert sound.submitted == {
        "operation": "music",
        "params": {
            "prompt": "calm piano",
            "seconds": 60,
            "model": MUSIC,
            "count": 1,
            "format": "flac",
            "bpm": 80,
            "instrumental": True,
        },
    }
    assert sound.headers["Authorization"] == f"Bearer {KEY}"
    assert sound.headers["Idempotency-Key"]


def test_a_finished_sound_is_saved_and_played_without_an_html_embed():
    emitter = Emitter()
    events = []

    async def emit(event):
        events.append(event)
        if event["type"] == "status":
            await emitter(event)

    answer, _, _ = run(
        done(), lambda t: t.make_music("calm piano", **ctx(__event_emitter__=emit))
    )
    assert isinstance(answer, str)
    assert "<audio" not in answer, "the player is on the message, not in the words"
    assert "/api/v1/files/file-1/content?attachment=true" in answer
    (files,) = [e for e in events if e["type"] == "chat:message:files"]
    assert files["data"]["files"] == [
        {
            "type": "audio",
            "id": "file-1",
            "url": "/api/v1/files/file-1/content",
            "name": "generated-music-calm-piano.flac",
            "content_type": "audio/flac",
        }
    ]
    assert not [e for e in events if e["type"] == "embeds"]
    said = " ".join(e["data"]["description"] for e in events if e["type"] == "status")
    assert f"https://hearth.example:5773/history?job={JOB}" in said
    emitter.assert_ends_done()


def test_the_saved_file_keeps_the_full_record_of_where_it_came_from():
    _, tool, _ = run(done(), lambda t: t.make_music("calm piano", **ctx()))
    (saved,) = tool._store_audio.calls
    assert saved["audio"] == AUDIO and saved["user"] == USER
    assert saved["kind"] == {
        "content_type": "audio/flac",
        "name": "generated-music-calm-piano",
    }
    meta = saved["metadata"]
    assert meta["kind"] == "audio" and meta["model"] == MUSIC
    assert meta["prompt"] == "calm piano" and meta["seconds"] == 30.0
    assert meta["chat_id"] == "chat-1" and meta["message_id"] == "msg-1"
    record = meta["media_output"]
    assert record.pop("origin")["created_at"].endswith("Z")
    assert record == {
        "schema": "opensuite.media-output/1",
        "asset": "sha256:" + hashlib.sha256(AUDIO).hexdigest(),
        "kind": "music",
        "media_type": "audio/flac",
        "bytes": len(AUDIO),
        "name": "generated-music-calm-piano.flac",
        "measured": {
            "seconds": 30.0,
            "sample_rate": 48000,
            "channels": 2,
            "loudness_lufs": -14.0,
            "peak_dbtp": -1.0,
            "width": None,
            "height": None,
            "fps": None,
        },
        "links": {"ui": f"/history?job={JOB}", "content": f"/v1/outputs/{OUT_A}"},
    }


def test_the_record_names_the_app_job_model_revision_licence_and_seed():
    _, tool, _ = run(done(), lambda t: t.make_music("calm piano", **ctx()))
    origin = tool._store_audio.calls[0]["metadata"]["media_output"]["origin"]
    assert origin["app"] == "opensoundroom" and origin["type"] == "generated"
    assert origin["job"] == JOB and origin["output"] == OUT_A
    assert origin["model"] == MUSIC and origin["revision"] == "d4a0b288"
    assert origin["licence"]["id"] == "MIT" and origin["seed"] == 41


def test_an_effect_with_two_versions_saves_and_plays_both():
    asked = {"model": EFFECTS, "prompt": "Crackling fire!"}
    outputs = [output(OUT_A, **asked), output(OUT_B, b"fLaC-two", **asked)]
    sound = Sound(
        [job(outputs=outputs, operation="sound_effect")],
        files={OUT_A: AUDIO, OUT_B: b"fLaC-two"},
    )
    answer, tool, _ = run(
        sound,
        lambda t: t.make_sound_effect(
            "crackling fire", seconds=10, count=2, seed=7, **ctx()
        ),
    )
    assert sound.submitted == {
        "operation": "sound_effect",
        "params": {
            "prompt": "crackling fire",
            "seconds": 10,
            "model": EFFECTS,
            "count": 2,
            "format": "flac",
            "seed": 7,
        },
    }
    assert answer.count("?attachment=true") == 2
    names = [c["kind"]["name"] for c in tool._store_audio.calls]
    assert names == [
        "generated-effect-crackling-fire-1",
        "generated-effect-crackling-fire-2",
    ]


def test_lyrics_turn_instrumental_off():
    sound = done()
    run(
        sound,
        lambda t: t.make_music("folk song", lyrics="la la", key="F# minor", **ctx()),
    )
    params = sound.submitted["params"]
    assert params["instrumental"] is False and params["lyrics"] == "la la"
    assert params["key"] == "F# minor"


@pytest.mark.parametrize(
    ("call", "words"),
    [
        (lambda t: t.make_music("x", seconds=900, **ctx()), "10 to 600 seconds"),
        (lambda t: t.make_sound_effect("x", seconds=45, **ctx()), "1 to 30 seconds"),
        (lambda t: t.make_sound_effect("x", count=9, **ctx()), "4 versions"),
        (lambda t: t.make_music("x", bpm=500, **ctx()), "30 to 300"),
        (lambda t: t.make_music("x", model="nope", **ctx()), MUSIC),
        (lambda t: t.make_music("", **ctx()), "describe"),
    ],
)
def test_a_value_the_model_cannot_use_is_refused_before_the_job(call, words):
    sound = done()
    answer, _, _ = run(sound, call)
    assert words in answer and sound.submitted is None


def test_an_option_a_model_does_not_take_is_named():
    limits = OPERATIONS["operations"][0]["models"][0]["limits"]
    plain = json.loads(json.dumps(OPERATIONS))
    plain["operations"][0]["models"][0]["limits"] = {
        **limits,
        "bpm": None,
        "accepts": ["seed"],
    }
    sound = done(operations=plain)
    answer, _, _ = run(sound, lambda t: t.make_music("x", bpm=90, **ctx()))
    assert "tempo" in answer and sound.submitted is None


def test_an_operation_that_is_not_ready_gives_its_reason():
    off = json.loads(json.dumps(OPERATIONS))
    off["operations"][0].update(ready=False, reason="the music model is not downloaded")
    sound = done(operations=off)
    answer, _, _ = run(sound, lambda t: t.make_music("x", **ctx()))
    assert "not downloaded" in answer and sound.submitted is None


def test_the_admins_default_model_is_used_when_none_is_named():
    two = json.loads(json.dumps(OPERATIONS))
    models = two["operations"][0]["models"]
    models.append({**models[0], "id": "other-music", "name": "Other", "default": False})
    sound = done(operations=two)
    run(sound, lambda t: t.make_music("x", **ctx()), default_music_model="other-music")
    assert sound.submitted["params"]["model"] == "other-music"


def test_queue_skips_the_wait_and_gives_the_link():
    sound = done()
    answer, tool, _ = run(sound, lambda t: t.make_music("x", mode="queue", **ctx()))
    assert sound.polls == 0 and tool._store_audio.calls == []
    assert JOB in answer and f"/history?job={JOB}" in answer


def test_a_slow_job_is_left_running_and_handed_back_with_its_link():
    sound = Sound([job("queued", summary="waiting for the graphics card")])
    answer, tool, gw = run(
        sound, lambda t: t.make_music("x", **ctx()), inline_wait_seconds=1
    )
    assert "waiting for the graphics card" in answer
    assert JOB in answer and f"/history?job={JOB}" in answer and "media_job" in answer
    assert not any("cancel" in path for _, path, _ in gw.requests)
    assert tool._store_audio.calls == []


def test_media_job_plays_a_finished_job_and_reports_a_running_one():
    running, _, _ = run(
        Sound([job("running", summary="Making sound 1 of 1")]),
        lambda t: t.media_job(JOB, **ctx()),
    )
    finished, tool, _ = run(
        Sound([job(outputs=[output()])]), lambda t: t.media_job(JOB, **ctx())
    )
    assert "Making sound 1 of 1" in running and "<audio" not in running
    assert "player is on this reply" in finished and len(tool._store_audio.calls) == 1


@pytest.mark.parametrize(
    ("args", "words"),
    [((JOB, "openspeakers"), "opensoundroom"), (("../../x", "opensoundroom"), "job")],
)
def test_media_job_takes_only_its_own_app_and_a_job_id(args, words):
    sound = done()
    answer, _, gw = run(sound, lambda t: t.media_job(*args, **ctx()))
    assert words in answer and gw.requests == []


@pytest.mark.parametrize(
    ("status", "body", "words"),
    [
        (
            422,
            {"code": "bad_params", "message": "too long", "field": "seconds"},
            "seconds: too long",
        ),
        (429, {"code": "queue_full", "message": "the queue is full"}, "queue is full"),
        (
            502,
            {
                "code": "source_unavailable",
                "message": "the music and sound service is not answering",
            },
            "not answering",
        ),
        (401, {"detail": "invalid or missing API key"}, "API key"),
    ],
)
def test_a_refusal_is_one_sentence(status, body, words):
    answer, _, _ = run(
        done(submit=(status, body)), lambda t: t.make_music("x", **ctx())
    )
    assert words in answer and "Traceback" not in answer


@pytest.mark.parametrize("status", [502, 503])
def test_a_service_that_is_down_is_not_said_to_have_refused(status):
    body = {"code": "source_unavailable", "message": "OpenSoundRoom is not answering."}
    answer, _, _ = run(
        done(submit=(status, body)), lambda t: t.make_music("x", **ctx())
    )
    assert "not answering" in answer and "refused" not in answer


def test_a_service_lost_while_waiting_still_hands_back_the_job():
    class Dropped(Sound):
        async def poll(self, request):
            body = {"code": "source_unavailable", "message": "OpenSoundRoom is down."}
            return web.json_response(body, status=502)

    answer, _, _ = run(Dropped(), lambda t: t.make_music("x", **ctx()))
    assert "is down" in answer and "media_job" in answer
    assert f"/history?job={JOB}" in answer


def test_an_unreachable_gateway_is_a_sentence():
    sound = done()
    answer, _, _ = run(
        sound,
        lambda t: t.make_music("x", **ctx()),
        sound_url="http://127.0.0.1:1/v1/sound",
    )
    assert "not answering" in answer


def test_no_api_key_is_said_without_calling_anything():
    sound = done()
    answer, _, gw = run(sound, lambda t: t.make_music("x", **ctx()), sound_key="")
    assert "API key" in answer and gw.requests == []


def test_a_failed_job_says_why():
    sound = Sound([job("failed", error="The model process ended (code 1).")])
    answer, _, _ = run(sound, lambda t: t.make_music("x", **ctx()))
    assert "The model process ended" in answer


def test_a_file_over_the_limit_is_refused():
    answer, tool, _ = run(done(), lambda t: t.make_music("x", **ctx()), max_mb=0)
    assert "too large" in answer and tool._store_audio.calls == []


def test_a_save_failure_is_a_sentence_and_the_job_stays_reachable():
    async def call(tool):
        tool._store_audio.fail = True
        return await tool.make_music("x", **ctx())

    answer, _, _ = run(done(), call)
    assert "could not save" in answer and f"/history?job={JOB}" in answer


def test_the_sound_is_kept_with_its_message_so_it_plays_after_a_reload():
    _, tool, _ = run(done(), lambda t: t.make_music("x", **ctx()))
    ((meta, files),) = tool._add_to_message.added
    assert meta == {"chat_id": "chat-1", "message_id": "msg-1"}
    assert [(f["type"], f["id"]) for f in files] == [("audio", "file-1")]


# --- the settings page's settings (media plan 7.1) ------------------------------------------


def test_the_valves_are_named_after_the_settings_page():
    valves = load_sounds_module().Tools.Valves()
    assert {
        "sound_url",
        "sound_key",
        "default_music_model",
        "default_effect_model",
        "default_music_seconds",
        "default_effect_seconds",
        "loudness_lufs",
        "music_prompt_template",
        "effect_prompt_template",
        "inline_wait_seconds",
    } <= set(type(valves).model_fields)
    assert valves.sound_url == "http://hearth-gateway:8000/v1/sound"
    assert (valves.default_music_seconds, valves.default_effect_seconds) == (60, 5)
    assert valves.inline_wait_seconds == 45 and valves.loudness_lufs is None


def test_the_chat_never_waits_longer_than_45_seconds():
    valves = load_sounds_module().Tools.Valves
    with pytest.raises(ValueError, match="inline_wait_seconds"):
        valves(inline_wait_seconds=600)


@pytest.mark.parametrize(
    ("method", "valve", "length"),
    [
        ("make_music", "default_music_seconds", 90),
        ("make_sound_effect", "default_effect_seconds", 8),
    ],
)
def test_the_default_length_comes_from_the_settings(method, valve, length):
    sound = done()
    run(sound, lambda t: getattr(t, method)("rain", **ctx()), **{valve: length})
    assert sound.submitted["params"]["seconds"] == length


@pytest.mark.parametrize(
    ("template", "sent"),
    [("warm, {{prompt}}, studio", "warm, rain, studio"), ("", "rain")],
)
def test_the_prompt_template_wraps_what_was_asked(template, sent):
    sound = done()
    run(
        sound,
        lambda t: t.make_music("rain", **ctx()),
        music_prompt_template=template,
    )
    assert sound.submitted["params"]["prompt"] == sent


def test_a_level_is_sent_only_to_a_service_that_takes_one():
    takes = json.loads(json.dumps(OPERATIONS))
    takes["operations"][0]["models"][0]["limits"]["accepts"].append("loudness_lufs")
    older, newer = done(), done(operations=takes)
    for sound in (older, newer):
        run(sound, lambda t: t.make_music("x", **ctx()), loudness_lufs=-18.0)
    assert "loudness_lufs" not in older.submitted["params"]
    assert newer.submitted["params"]["loudness_lufs"] == -18.0


def test_the_file_is_kept_exactly_as_the_service_made_it():
    """OpenSoundRoom sets the level itself; a second pass here would be a second, unrecorded change."""
    _, tool, _ = run(done(), lambda t: t.make_music("x", **ctx()))
    assert tool._store_audio.calls[0]["audio"] == AUDIO
    assert "ffmpeg" not in TOOL_PATH.read_text()


@pytest.mark.parametrize(
    ("mode", "words"), [("draft", "not available yet"), ("later", "now or queue")]
)
def test_a_mode_that_cannot_be_used_submits_nothing(mode, words):
    sound = done()
    answer, _, _ = run(sound, lambda t: t.make_music("x", mode=mode, **ctx()))
    assert words in answer and sound.submitted is None


# --- the shared shape of the tools ----------------------------------------------------------


def class_source(module, name):
    text = Path(module.__file__).read_text()
    node = next(
        n
        for n in ast.parse(text).body
        if isinstance(n, ast.ClassDef) and n.name == name
    )
    return ast.get_source_segment(text, node)


def test_the_copied_helpers_match_the_switchboard():
    """Open WebUI loads each tool from one source text, so these are copies; they must not drift."""
    ours, theirs = load_sounds_module(), load_tool_module()
    assert inspect.getsource(ours._read_bounded) == inspect.getsource(
        theirs._read_bounded
    )
    assert class_source(ours, "_GatewayError") == class_source(theirs, "_GatewayError")
    for name in ("_done", "_link_to_message", "_status", "_store", "_store_audio"):
        assert inspect.getsource(getattr(ours.Tools, name)) == inspect.getsource(
            getattr(theirs.Tools, name)
        ), name


def test_the_public_methods_are_the_three_tools_and_say_when_to_use_them():
    tools = load_sounds_module().Tools
    public = sorted(
        n
        for n in dir(tools)
        if not n.startswith("_") and inspect.iscoroutinefunction(getattr(tools, n))
    )
    assert public == ["make_music", "make_sound_effect", "media_job"]
    assert "music" in tools.make_music.__doc__.lower()
    assert "sound effect" in tools.make_sound_effect.__doc__.lower()
    assert "ready" in tools.media_job.__doc__.lower()


def test_the_tool_names_no_model_and_draws_no_player():
    source = TOOL_PATH.read_text()
    assert "ace-step" not in source and "moss" not in source
    assert "HTMLResponse" not in source and "<script" not in source
