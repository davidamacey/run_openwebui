"""Unit tests for the Hearth conversation tool (one audio file from a back-and-forth between named voices).

OpenSpeakers and the gateway are one tiny aiohttp server on loopback (see test_switchboard_tool.py).
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
from pathlib import Path

import pytest
from aiohttp import web
from test_switchboard_tool import (
    SECRET,
    Emitter,
    FakeStore,
    Gateway,
    load_tool_module,
)

TOOL_PATH = (
    Path(__file__).resolve().parents[3] / "hearth/webui/tools/hearth_conversation.py"
)
JOB_ID = "44444444-4444-4444-4444-444444444444"
GRANDMA = "55555555-5555-5555-5555-555555555555"
STATUS = ("GET", "/v1/hearth/status")
SAVED = ("GET", "/api/voices")
SUBMIT = ("POST", "/api/tts/script")
JOB = ("GET", f"/api/tts/jobs/{JOB_ID}")
CANCEL = ("DELETE", f"/api/tts/jobs/{JOB_ID}")
AUDIO = ("GET", f"/api/tts/jobs/{JOB_ID}/audio")
MP3 = b"ID3conversation"
CHAT = [
    {"speaker": "Anna", "text": "Did you feed the cat?"},
    {"speaker": "Ben", "text": "Yes, this morning."},
    {"speaker": "anna", "text": "Thank you!"},
]


def model(model_id, name, *capabilities, **more):
    return {
        "id": model_id,
        "name": name,
        "kind": "speech",
        "capabilities": list(capabilities),
        "state": "stopped",
        "gpu": 0,
        "available": True,
        "reason": None,
        **more,
    }


KOKORO = model("kokoro", "Kokoro", "low-latency")
F5 = model("f5-tts", "F5-TTS", "voice-cloning")
QWEN = model("qwen3-tts", "Qwen3 TTS", "voice-cloning")


def voice(voice_id, name, gender="female", language="en"):
    return {
        "id": voice_id,
        "name": name,
        "language": language,
        "gender": gender,
        "model_id": "x",
    }


PRESETS = {
    "kokoro": [
        voice("jf_alpha", "Alpha", language="ja"),
        voice("af_heart", "Heart"),
        voice("af_bella", "Bella"),
        voice("am_adam", "Adam", "male"),
    ],
    "f5-tts": [],
    "qwen3-tts": [voice("Ryan", "Ryan", "male"), voice("Vivian", "Vivian")],
}
SAVED_LIST = {
    "voices": [{"id": GRANDMA, "name": "Grandma", "model_id": "f5-tts"}],
    "total": 1,
}


def load_conversation_module():
    spec = importlib.util.spec_from_file_location("hearth_conversation", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def job(status, error=None, seconds=None):
    return {
        "id": JOB_ID,
        "model_id": "kokoro",
        "status": status,
        "error_message": error,
        "duration_seconds": seconds,
    }


class Speakers:
    """Fake gateway feed plus OpenSpeakers: records the script sent, walks the job through `states`."""

    def __init__(self, models=(KOKORO, F5), states=None, audio=MP3, submit=None):
        self.models = list(models)
        self.states = states or [job("complete", seconds=4.5)]
        self.audio = audio
        self.submit_answer = submit or (
            202,
            {"job_id": JOB_ID, "status": "pending", "message": "Job queued"},
        )
        self.script = None
        self.polls = 0

    def routes(self):
        routes = {
            STATUS: (200, {"models": self.models}),
            SAVED: (200, SAVED_LIST),
            SUBMIT: self.submit,
            JOB: self.poll,
            CANCEL: (204, None),
            AUDIO: self.download,
        }
        for model_id, voices in PRESETS.items():
            routes[("GET", f"/api/voices/builtin/{model_id}")] = (200, voices)
        return routes

    async def submit(self, request):
        self.script = await request.json()
        status, payload = self.submit_answer
        return web.json_response(payload, status=status)

    async def poll(self, request):
        self.polls += 1
        return web.json_response(self.states[min(self.polls - 1, len(self.states) - 1)])

    async def download(self, request):
        if self.audio is None:
            return web.json_response({"detail": "Job not found"}, status=404)
        return web.Response(body=self.audio, content_type="audio/mpeg")


def make_tool(gateway, key=SECRET):
    tool = load_conversation_module().Tools()
    tool.valves.gateway_url = gateway.url
    tool.valves.speech_url = gateway.url
    tool.valves.api_key = key
    tool.valves.timeout_s = 2
    tool.valves.conversation_timeout_s = 5
    tool.valves.conversation_poll_s = 0.01
    tool._store_audio = FakeStore()
    return tool


def run(service, call, routes=None, key=SECRET):
    """Run `call(tool)` against the fake service; return (result, gateway)."""

    async def go():
        async with Gateway({**service.routes(), **(routes or {})}) as gw:
            tool = make_tool(gw, key)
            gw.store = tool._store_audio
            return await call(tool), gw

    return asyncio.run(go())


def talk(turns=CHAT, voices=None, model="", **kw):
    return lambda t: t.generate_conversation(turns, voices=voices, model=model, **kw)


def posted(gateway):
    return [path for method, path, _ in gateway.requests if method == "POST"]


def test_a_conversation_becomes_one_saved_audio_file_with_a_player():
    emitter = Emitter()
    service = Speakers(
        states=[job("pending"), job("running"), job("complete", seconds=4.5)]
    )
    result, gw = run(
        service,
        talk(
            voices={"Anna": "heart", "Ben": "am_adam"},
            __user__={"id": "u1"},
            __chat_id__="chat-1",
            __message_id__="msg-1",
            __event_emitter__=emitter,
        ),
    )
    assert service.script == {
        "model_id": "kokoro",
        "speakers": [{"voice_id": "af_heart"}, {"voice_id": "am_adam"}],
        "turns": [
            {"speaker": 0, "text": "Did you feed the cat?"},
            {"speaker": 1, "text": "Yes, this morning."},
            {"speaker": 0, "text": "Thank you!"},
        ],
        "output_format": "mp3",
    }
    assert service.polls == 3
    (stored,) = gw.store.calls
    assert stored["audio"] == MP3 and stored["user"] == {"id": "u1"}
    assert stored["kind"] == {"name": "conversation"}
    assert stored["metadata"] == {
        "kind": "audio",
        "model": "kokoro",
        "prompt": "Anna: Did you feed the cat?\nBen: Yes, this morning.\nAnna: Thank you!",
        "voice": "Anna: Heart, Ben: Adam",
        "seconds": 4.5,
        "chat_id": "chat-1",
        "message_id": "msg-1",
    }
    page, text = result
    html = page.body.decode()
    assert page.headers["Content-Disposition"] == "inline"
    assert html.count("<audio controls") == 1
    assert 'src="/api/v1/files/file-1/content"' in html
    assert "saved" in text and "Kokoro" in text and "Anna: Heart" in text
    assert SECRET not in html + text + json.dumps(emitter.events)
    assert all(auth == f"Bearer {SECRET}" for _, _, auth in gw.requests)
    emitter.assert_ends_done()


def test_a_saved_voice_is_picked_by_name_and_needs_a_cloning_model():
    service = Speakers()
    result, gw = run(
        service,
        talk(voices={"Anna": "grandma", "Ben": "Grandma"}),
    )
    assert service.script["model_id"] == "f5-tts"
    assert service.script["speakers"] == [{"voice_id": GRANDMA}] * 2
    assert gw.store.calls[0]["metadata"]["voice"] == "Anna: Grandma, Ben: Grandma"
    assert "F5-TTS" in result[1]


def test_speakers_without_a_voice_get_different_preset_voices():
    service = Speakers()
    result, _ = run(service, talk())
    assert service.script["speakers"] == [
        {"voice_id": "af_heart"},
        {"voice_id": "am_adam"},
    ]
    assert "Anna: Heart" in result[1] and "Ben: Adam" in result[1]


def test_a_preset_already_chosen_is_not_given_to_another_speaker():
    service = Speakers()
    run(service, talk(voices={"Ben": "Heart"}))
    anna, ben = (s["voice_id"] for s in service.script["speakers"])
    assert ben == "af_heart" and anna != ben


def test_a_saved_and_a_preset_voice_use_a_model_that_has_both():
    service = Speakers(models=[KOKORO, F5, QWEN])
    run(service, talk(voices={"Anna": "Grandma", "Ben": "Ryan"}))
    assert service.script["model_id"] == "qwen3-tts"
    assert service.script["speakers"] == [{"voice_id": GRANDMA}, {"voice_id": "Ryan"}]


def test_a_saved_and_a_preset_voice_without_such_a_model_is_explained():
    service = Speakers()
    text, gw = run(service, talk(voices={"Anna": "Grandma", "Ben": "Heart"}))
    assert posted(gw) == [] and "Grandma" in text and "Heart" in text
    assert "together" in text


def test_a_model_without_preset_voices_asks_for_a_voice_for_everyone():
    service = Speakers()
    text, gw = run(service, talk(voices={"Anna": "Grandma"}))
    assert posted(gw) == [] and "Ben" in text and "voice" in text


def test_an_unknown_voice_lists_the_saved_and_preset_voices():
    emitter = Emitter()
    service = Speakers()
    text, gw = run(
        service, talk(voices={"Anna": "Uncle Bob"}, __event_emitter__=emitter)
    )
    assert posted(gw) == []
    assert "Uncle Bob" in text and "Grandma" in text and "Heart" in text
    emitter.assert_ends_done()


def test_the_named_model_is_used():
    service = Speakers(models=[KOKORO, F5, QWEN])
    run(service, talk(voices={"Anna": "Grandma", "Ben": "Grandma"}, model="qwen3 tts"))
    assert service.script["model_id"] == "qwen3-tts"


def test_a_named_model_that_cannot_clone_is_refused_for_a_saved_voice():
    service = Speakers()
    text, gw = run(
        service, talk(voices={"Anna": "Grandma", "Ben": "Grandma"}, model="kokoro")
    )
    assert posted(gw) == [] and "Kokoro" in text and "saved voice" in text


def test_an_unavailable_named_model_gives_the_reason():
    busy = dict(KOKORO, available=False, reason="the voice GPU is busy")
    text, gw = run(Speakers(models=[busy, F5]), talk(model="kokoro"))
    assert posted(gw) == [] and "the voice GPU is busy" in text


def test_an_unknown_model_lists_the_choices():
    text, gw = run(Speakers(), talk(model="banana"))
    assert posted(gw) == [] and "banana" in text and "kokoro" in text


def test_no_usable_speech_model_gives_the_reason():
    down = dict(KOKORO, available=False, reason="needs the second GPU")
    text, gw = run(Speakers(models=[down]), talk())
    assert posted(gw) == [] and "needs the second GPU" in text


@pytest.mark.parametrize(
    ("turns", "voices", "words"),
    [
        ([], None, "no turns"),
        ("Anna: hello", None, "list of turns"),
        (["hello"], None, "turn 1"),
        ([{"text": "hello"}], None, "turn 1"),
        ([{"speaker": "Anna", "text": "  "}], None, "no turns"),
        (
            [{"speaker": name, "text": "hi"} for name in "ABCDE"],
            None,
            "4 speakers",
        ),
        ([{"speaker": "A", "text": "hi"}] * 501, None, "500 turns"),
        ([{"speaker": "A", "text": "x" * 20001}], None, "20000 characters"),
        (CHAT, {"Carl": "Heart"}, "carl"),
        (CHAT, ["Heart"], "voices"),
    ],
)
def test_a_bad_script_is_a_sentence_and_nothing_is_called(turns, voices, words):
    text, gw = run(Speakers(), talk(turns, voices))
    assert gw.requests == []
    assert words in text.lower() and "Traceback" not in text


def test_missing_api_key_answers_without_calling():
    text, gw = run(Speakers(), talk(), key="")
    assert gw.requests == [] and "API key" in text


def test_a_failed_job_is_a_sentence_with_the_reason():
    emitter = Emitter()
    service = Speakers(states=[job("failed", error="out of memory")])
    text, gw = run(service, talk(__event_emitter__=emitter))
    assert "out of memory" in text and gw.store.calls == []
    emitter.assert_ends_done()


def test_a_cancelled_job_is_a_sentence():
    text, _ = run(Speakers(states=[job("cancelled")]), talk())
    assert "cancel" in text.lower()


def test_a_job_that_never_finishes_is_cancelled_after_the_deadline():
    def call(tool):
        tool.valves.conversation_timeout_s = 1
        return talk()(tool)

    service = Speakers(states=[job("running")])
    text, gw = run(service, call)
    assert "stopped waiting" in text.lower() and service.polls >= 2
    assert gw.requests[-1][:2] == CANCEL


@pytest.mark.parametrize(
    ("status", "detail", "words"),
    [
        (400, "Voice 'Grandma' does not fit model f5-tts", "does not fit"),
        (409, "Model kokoro is disabled", "disabled"),
        (422, [{"msg": "bad"}], "could not use"),
        (500, "boom secret", "could not make"),
    ],
)
def test_submit_errors_are_sentences(status, detail, words):
    service = Speakers(submit=(status, {"detail": detail}))
    text, gw = run(service, talk())
    assert words in text and "boom" not in text and gw.store.calls == []


def test_a_missing_result_is_a_sentence():
    text, gw = run(Speakers(audio=None), talk())
    assert "no longer" in text and gw.store.calls == []


def test_a_result_over_the_size_limit_is_not_saved():
    def call(tool):
        tool._max_bytes = 4
        return talk()(tool)

    text, gw = run(Speakers(), call)
    assert "too large" in text and gw.store.calls == []


def test_the_size_limit_is_a_fixed_bound():
    assert load_conversation_module().Tools()._max_bytes == 100 * 1024 * 1024


def test_save_failure_is_a_sentence():
    def call(tool):
        tool._store_audio.fail = True
        return talk()(tool)

    text, _ = run(Speakers(), call)
    assert "could not save" in text and "disk full" not in text


def test_voice_service_down_is_a_sentence():
    def call(tool):
        tool.valves.speech_url = "http://127.0.0.1:1"
        return talk()(tool)

    text, _ = run(Speakers(), call)
    assert "not answering" in text and "Traceback" not in text


def test_the_tool_says_when_to_use_it():
    tools = load_conversation_module().Tools
    doc = tools.generate_conversation.__doc__.lower()
    assert "conversation" in doc and "one audio file" in doc and "voice" in doc
    public = [
        n
        for n in dir(tools)
        if not n.startswith("_") and inspect.iscoroutinefunction(getattr(tools, n))
    ]
    assert public == ["generate_conversation"]


def test_the_copied_helpers_match_the_switchboard():
    """Open WebUI loads each tool from one source text, so these are copies; they must not drift."""
    ours, theirs = load_conversation_module(), load_tool_module()
    assert inspect.getsource(ours._read_bounded) == inspect.getsource(
        theirs._read_bounded
    )
    for name in ("_link_to_message", "_player", "_store", "_store_audio", "_status"):
        assert inspect.getsource(getattr(ours.Tools, name)) == inspect.getsource(
            getattr(theirs.Tools, name)
        ), name
