"""Unit tests for the Hearth recordings tool (OpenAudio: clean, separate, diarize, transcribe).

OpenAudio is a tiny aiohttp server on loopback (see test_switchboard_tool.py for why not aioresponses).
"""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import inspect
import json
import sys
import types
from pathlib import Path

import pytest
from aiohttp import web
from test_switchboard_tool import (
    SHOWN,
    Emitter,
    FakeFiles,
    FakeMessageFiles,
    FakeStore,
    Gateway,
    load_tool_module,
)

TOOL_PATH = (
    Path(__file__).resolve().parents[3] / "hearth/webui/tools/hearth_recordings.py"
)

JOB_ID = "11111111-1111-1111-1111-111111111111"
OUT_A = "22222222-2222-2222-2222-222222222222"
OUT_B = "33333333-3333-3333-3333-333333333333"
SUBMIT = ("POST", "/v1/jobs")
POLL = ("GET", f"/v1/jobs/{JOB_ID}")
WAV = b"RIFF....WAVEclean"
REST = b"RIFF....WAVErest"
FILES = [{"id": "f1", "type": "file", "name": "party.wav"}]
USER = {"id": "u1", "role": "user"}


def output(out_id, name, kind="audio", fmt="wav", media="audio/wav"):
    return {
        "id": out_id,
        "name": name,
        "kind": kind,
        "format": fmt,
        "media_type": media,
        "bytes": 10,
        "url": f"/v1/outputs/{out_id}",
    }


def job(status, operation="clean", outputs=(), summary="", error=None):
    return {
        "job_id": JOB_ID,
        "operation": operation,
        "status": status,
        "progress": 0.5,
        "summary": summary,
        "outputs": list(outputs),
        "error": error,
    }


class OpenAudio:
    """Fake OpenAudio: records the submission, walks a job through `states`, serves the output files."""

    def __init__(self, states, outputs=None, submit_status=202):
        self.states = list(states)
        self.files = outputs or {}
        self.submit_status = submit_status
        self.submitted = None
        self.polls = 0

    def routes(self):
        routes = {SUBMIT: self.submit, POLL: self.poll}
        for out_id in self.files:
            routes[("GET", f"/v1/outputs/{out_id}")] = self.download(out_id)
        return routes

    async def submit(self, request):
        form = await request.post()
        self.submitted = {
            "file": form["file"].file.read(),
            "filename": form["file"].filename,
            "operation": form["operation"],
            "params": json.loads(form.get("params") or "{}"),
            "auth": request.headers.get("Authorization"),
        }
        if self.submit_status != 202:
            return web.json_response(
                {"detail": "no", "code": "x"}, status=self.submit_status
            )
        return web.json_response(
            {"job_id": JOB_ID, "status": "queued", "poll": f"/v1/jobs/{JOB_ID}"},
            status=202,
        )

    async def poll(self, request):
        self.polls += 1
        index = min(self.polls - 1, len(self.states) - 1)
        return web.json_response(self.states[index])

    def download(self, out_id):
        async def handler(request):
            body = self.files[out_id]
            if body is None:
                return web.json_response({"detail": "gone", "code": "x"}, status=404)
            return web.Response(body=body, content_type="audio/wav")

        return handler


def load_recordings_module():
    spec = importlib.util.spec_from_file_location("hearth_recordings", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_tool(gateway):
    tool = load_recordings_module().Tools()
    tool.valves.audio_url = gateway.url
    tool._store_audio = FakeStore()
    tool._add_to_message = FakeMessageFiles()
    return tool


def audio_tool(gateway):
    tool = make_tool(gateway)
    tool.valves.audio_poll_s = 0.01
    tool.valves.audio_timeout_s = 5
    tool._read_chat_file = FakeFiles({"f1": ("party.wav", "audio/wav", b"RIFFinput")})
    return tool


def run(oa, call, routes=None):
    """Run `call(tool)` against a fake OpenAudio (and optional extra routes); return (result, gateway)."""

    async def go():
        async with Gateway({**oa.routes(), **(routes or {})}) as gw:
            tool = audio_tool(gw)
            gw.store = tool._store_audio
            return await call(tool), gw

    return asyncio.run(go())


def ctx(**kw):
    kw.setdefault("__files__", FILES)
    kw.setdefault("__user__", USER)
    kw.setdefault("__chat_id__", "chat-1")
    kw.setdefault("__message_id__", "msg-1")
    return kw


def text_ctx(**kw):
    """The injected arguments the text answers (who_spoke_when, transcribe_audio) take."""
    kw.setdefault("__files__", FILES)
    kw.setdefault("__user__", USER)
    return kw


def test_clean_audio_submits_polls_and_saves_the_result_as_an_audio_file():
    emitter = Emitter()
    done = job(
        "succeeded", outputs=[output(OUT_A, "party-clean.wav")], summary="Cleaned"
    )
    oa = OpenAudio([job("queued"), job("running"), done], outputs={OUT_A: WAV})
    text, gw = run(oa, lambda t: t.clean_audio(**ctx(__event_emitter__=emitter)))
    assert oa.submitted["operation"] == "clean"
    assert oa.submitted["file"] == b"RIFFinput"
    assert oa.submitted["filename"] == "party.wav"
    assert oa.polls == 3
    (stored,) = gw.store.calls
    assert stored["audio"] == WAV and stored["user"] == USER
    assert stored["metadata"] == {
        "kind": "audio",
        "model": "openaudio",
        "operation": "clean",
        "prompt": "clean: party.wav",
        "chat_id": "chat-1",
        "message_id": "msg-1",
    }
    assert emitter.files() == [[SHOWN]]
    assert "saved" in text and "speech.mp3" in text
    emitter.assert_ends_done()


def test_audio_service_gets_no_hearth_key():
    oa = OpenAudio([job("succeeded", outputs=[output(OUT_A, "a.wav")])], {OUT_A: WAV})
    _, gw = run(oa, lambda t: t.clean_audio(**ctx()))
    assert oa.submitted["auth"] is None
    assert all(auth is None for _, _, auth in gw.requests)
    assert "api_key" not in load_recordings_module().Tools.Valves.model_fields


def test_an_instant_answer_from_the_submit_needs_no_polling():
    oa = OpenAudio([], {OUT_A: WAV})

    async def instant(request):
        await oa.submit(request)
        return web.json_response(
            job("succeeded", outputs=[output(OUT_A, "a.wav")]), status=200
        )

    result, gw = run(oa, lambda t: t.clean_audio(**ctx()), routes={SUBMIT: instant})
    assert oa.polls == 0 and len(gw.store.calls) == 1
    assert "saved" in result


def test_separate_sound_sends_the_prompt_and_saves_the_sound_and_the_rest():
    done = job(
        "succeeded",
        operation="separate",
        outputs=[output(OUT_A, "horn.wav"), output(OUT_B, "rest.wav")],
    )
    oa = OpenAudio([done], outputs={OUT_A: WAV, OUT_B: REST})
    emitter = Emitter()
    text, gw = run(
        oa, lambda t: t.separate_sound("car horn", **ctx(__event_emitter__=emitter))
    )
    assert oa.submitted["operation"] == "separate"
    assert oa.submitted["params"] == {"prompt": "car horn"}
    assert [c["audio"] for c in gw.store.calls] == [WAV, REST]
    assert gw.store.calls[0]["metadata"]["prompt"] == "separate: car horn"
    assert emitter.files() == [[SHOWN, SHOWN]]
    assert "car horn" in text


def test_separate_sound_needs_a_description():
    oa = OpenAudio([job("queued")])
    text, _ = run(oa, lambda t: t.separate_sound("  ", **ctx()))
    assert oa.submitted is None and "describe" in text.lower()


def test_who_spoke_when_returns_the_summary_and_the_report_text():
    report = output(OUT_A, "speakers.txt", kind="report", fmt="txt", media="text/plain")
    done = job(
        "succeeded",
        operation="diarize",
        outputs=[report],
        summary="2 speakers in 1:10",
    )
    oa = OpenAudio([done], outputs={OUT_A: b"SPEAKER_00 0.0-5.0\nSPEAKER_01 5.0-9.0\n"})
    text, gw = run(oa, lambda t: t.who_spoke_when(**text_ctx()))
    assert oa.submitted["operation"] == "diarize"
    assert "2 speakers in 1:10" in text and "SPEAKER_01 5.0-9.0" in text
    assert gw.store.calls == []


def test_a_long_report_is_cut_to_a_readable_length():
    report = output(OUT_A, "t.txt", kind="labels", fmt="txt", media="text/plain")
    oa = OpenAudio(
        [job("succeeded", operation="transcribe", outputs=[report], summary="done")],
        {OUT_A: b"word " * 5000},
    )
    text, _ = run(oa, lambda t: t.transcribe_audio(**text_ctx()))
    assert len(text) < 7000 and "cut" in text


def test_transcribe_audio_passes_the_language():
    oa = OpenAudio([job("succeeded", operation="transcribe", summary="Hello there")])
    text, _ = run(oa, lambda t: t.transcribe_audio(language="de", **text_ctx()))
    assert oa.submitted["operation"] == "transcribe"
    assert oa.submitted["params"] == {"language": "de"}
    assert "Hello there" in text


def test_transcribe_without_a_language_sends_no_params():
    oa = OpenAudio([job("succeeded", operation="transcribe", summary="Hi")])
    run(oa, lambda t: t.transcribe_audio(**text_ctx()))
    assert oa.submitted["params"] == {}


def test_a_failed_job_is_a_sentence_with_the_reason():
    emitter = Emitter()
    oa = OpenAudio([job("running"), job("failed", error="model ran out of memory")])
    text, gw = run(oa, lambda t: t.clean_audio(**ctx(__event_emitter__=emitter)))
    assert "could not" in text.lower() and "model ran out of memory" in text
    assert "Traceback" not in text and gw.store.calls == []
    emitter.assert_ends_done()


def test_a_cancelled_job_is_a_sentence():
    oa = OpenAudio([job("cancelled")])
    text, _ = run(oa, lambda t: t.clean_audio(**ctx()))
    assert "cancel" in text.lower()


def test_a_job_that_never_finishes_times_out_with_a_sentence():
    oa = OpenAudio([job("running")])

    def call(tool):
        tool.valves.audio_timeout_s = 1
        return tool.clean_audio(**ctx())

    text, _ = run(oa, call)
    assert "stopped waiting" in text.lower() and oa.polls >= 2


def test_service_unreachable_is_a_sentence():
    async def go():
        async with Gateway({}) as gw:
            tool = audio_tool(gw)
            tool.valves.audio_url = "http://127.0.0.1:1"
            return await tool.clean_audio(**ctx())

    text = asyncio.run(go())
    assert "not answering" in text and "Traceback" not in text


@pytest.mark.parametrize(
    ("status", "words"),
    [
        (413, "too large"),
        (422, "could not read"),
        (503, "not ready"),
        (500, "could not"),
    ],
)
def test_submit_errors_are_sentences(status, words):
    oa = OpenAudio([], submit_status=status)
    text, _ = run(oa, lambda t: t.clean_audio(**ctx()))
    assert words in text.lower() and "Traceback" not in text


def test_a_missing_result_file_is_a_sentence():
    oa = OpenAudio([job("succeeded", outputs=[output(OUT_A, "a.wav")])], {OUT_A: None})
    text, gw = run(oa, lambda t: t.clean_audio(**ctx()))
    assert "result" in text.lower() and gw.store.calls == []


def test_a_job_with_no_audio_result_says_so():
    oa = OpenAudio([job("succeeded", outputs=[], summary="Nothing to clean")])
    text, _ = run(oa, lambda t: t.clean_audio(**ctx()))
    assert "no audio" in text.lower()


def test_save_failure_is_a_sentence():
    oa = OpenAudio([job("succeeded", outputs=[output(OUT_A, "a.wav")])], {OUT_A: WAV})

    def call(tool):
        tool._store_audio.fail = True
        return tool.clean_audio(**ctx())

    text, _ = run(oa, call)
    assert "could not save" in text


def test_no_attached_file_does_not_call_the_service():
    oa = OpenAudio([job("queued")])
    text, _ = run(oa, lambda t: t.clean_audio(**ctx(__files__=[])))
    assert oa.submitted is None and "attach" in text.lower()


def test_a_file_is_picked_by_its_name_when_several_are_attached():
    oa = OpenAudio([job("succeeded", outputs=[output(OUT_A, "a.wav")])], {OUT_A: WAV})
    files = [*FILES, {"id": "f2", "type": "file", "name": "other.wav"}]
    run(oa, lambda t: t.clean_audio(file="PARTY.wav", **ctx(__files__=files)))
    assert oa.submitted["filename"] == "party.wav"


def test_several_files_and_no_name_asks_which_one():
    oa = OpenAudio([job("queued")])
    files = [*FILES, {"id": "f2", "type": "file", "name": "other.wav"}]
    text, _ = run(oa, lambda t: t.clean_audio(**ctx(__files__=files)))
    assert oa.submitted is None and "party.wav" in text and "other.wav" in text


def test_the_four_tools_say_when_to_use_them():
    tools = load_recordings_module().Tools
    for name in ("clean_audio", "separate_sound", "who_spoke_when", "transcribe_audio"):
        doc = getattr(tools, name).__doc__.lower()
        assert "audio" in doc or "recording" in doc, name


def test_the_default_audio_address_is_the_container_name():
    assert (
        load_recordings_module().Tools().valves.audio_url == "http://openaudio-api:8080"
    )


def test_public_methods_are_exactly_the_recording_tools():
    tools = load_recordings_module().Tools
    public = sorted(
        n
        for n in dir(tools)
        if not n.startswith("_") and inspect.iscoroutinefunction(getattr(tools, n))
    )
    assert public == [
        "clean_audio",
        "separate_sound",
        "transcribe_audio",
        "who_spoke_when",
    ]


def class_source(module, name):
    """`inspect.getsource` cannot find a class of a module that is not in sys.modules."""
    text = Path(module.__file__).read_text()
    node = next(
        n
        for n in ast.parse(text).body
        if isinstance(n, ast.ClassDef) and n.name == name
    )
    return ast.get_source_segment(text, node)


def test_the_copied_helpers_match_the_switchboard():
    """Open WebUI loads each tool from one source text, so these are copies; they must not drift."""
    ours, theirs = load_recordings_module(), load_tool_module()
    assert inspect.getsource(ours._read_bounded) == inspect.getsource(
        theirs._read_bounded
    )
    assert class_source(ours, "_GatewayError") == class_source(theirs, "_GatewayError")
    for name in ("MB", "MAX_AUDIO_BYTES"):
        assert getattr(ours, name) == getattr(theirs, name), name
    assert ours.UUID_RE.pattern == theirs.UUID_RE.pattern
    for name in (
        "_done",
        "_link_to_message",
        "_pick_audio_file",
        "_add_to_message",
        "_read_chat_file",
        "_show",
        "_status",
        "_store",
        "_store_audio",
    ):
        assert inspect.getsource(getattr(ours.Tools, name)) == inspect.getsource(
            getattr(theirs.Tools, name)
        ), name


@pytest.fixture
def stored_file(tmp_path, monkeypatch):
    """Stand-ins for Open WebUI's file records and storage, so the real reader runs."""
    path = tmp_path / "big.wav"
    path.write_bytes(b"x" * (2 * 1024 * 1024))

    record = types.SimpleNamespace(
        user_id="u1",
        filename="big.wav",
        meta={"content_type": "audio/wav"},
        path=str(path),
    )

    class Files:
        @staticmethod
        async def get_file_by_id(file_id):
            return record

    class Storage:
        @staticmethod
        def get_file(stored_path):
            return stored_path

    modules = {
        "open_webui": types.ModuleType("open_webui"),
        "open_webui.models": types.ModuleType("open_webui.models"),
        "open_webui.models.files": types.SimpleNamespace(Files=Files),
        "open_webui.storage": types.ModuleType("open_webui.storage"),
        "open_webui.storage.provider": types.SimpleNamespace(Storage=Storage),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)


def test_a_file_over_the_local_limit_is_refused_before_it_is_read(stored_file):
    oa = OpenAudio([job("queued")])

    async def go():
        async with Gateway(oa.routes()) as gw:
            tool = make_tool(gw)
            tool.valves.audio_url = gw.url
            tool.valves.audio_max_mb = 1
            return await tool.clean_audio(**ctx())

    text = asyncio.run(go())
    assert "too large" in text.lower() and "1 MB" in text and oa.submitted is None


def test_a_file_under_the_local_limit_is_sent(stored_file):
    oa = OpenAudio([job("succeeded", outputs=[output(OUT_A, "a.wav")])], {OUT_A: WAV})

    async def go():
        async with Gateway(oa.routes()) as gw:
            tool = make_tool(gw)
            tool.valves.audio_url = gw.url
            tool.valves.audio_poll_s = 0.01
            tool.valves.audio_max_mb = 5
            gw.store = tool._store_audio
            return await tool.clean_audio(**ctx())

    result = asyncio.run(go())
    assert oa.submitted, result
    assert len(oa.submitted["file"]) == 2 * 1024 * 1024


def test_a_large_result_sent_in_several_chunks_is_saved_whole():
    """aiohttp's `content.read(n)` returns only what has arrived; a 600 KB file must not be cut to the first chunk."""
    big = bytes(range(256)) * 2400

    async def in_chunks(request):
        response = web.StreamResponse()
        response.content_type = "audio/flac"
        await response.prepare(request)
        for start in range(0, len(big), 20000):
            await response.write(big[start : start + 20000])
            await asyncio.sleep(0.01)
        return response

    done = job("succeeded", outputs=[output(OUT_A, "party-clean.flac")])
    oa = OpenAudio([done], outputs={OUT_A: WAV})
    _, gw = run(
        oa,
        lambda t: t.clean_audio(**ctx()),
        routes={("GET", f"/v1/outputs/{OUT_A}"): in_chunks},
    )
    (stored,) = gw.store.calls
    assert len(stored["audio"]) == len(big) and stored["audio"] == big


# The full transcript. Shapes follow the running OpenAudio: a finished job names its recording, its summary ends
# in a cut-off preview of the words, and the transcript is read page by page.
REC_ID = "0a67fe4a-7b1a-4e6b-94b0-d995b542b704"
TRANSCRIPT = ("GET", f"/api/v1/recordings/{REC_ID}/transcript")
SPEAKER_X = "657079e8-4dba-43cf-9c02-f21d8b6cfc37"
SPEAKER_Y = "038efb12-fa28-470f-9d00-873d6616932c"
STATS = "Transcribed 4 segments, 9 words with nvidia/parakeet-tdt-0.6b-v3"
SUMMARY = (
    "Found 2 speakers in 13 turns, 2 s of overlapping speech. "
    f"{STATS}: Hello? Oh, hello. I didn't know you were there. Neither d..."
)


def transcribed(summary=SUMMARY, operation="transcribe", outputs=(), rec_id=REC_ID):
    done = job("succeeded", operation=operation, outputs=outputs, summary=summary)
    done["recording"] = {"id": rec_id, "name": "party", "url": "http://x/r/1"}
    return done


def segment(start, text, speaker=SPEAKER_X):
    return {
        "annotation": {
            "id": "367b91d4-07af-4873-85e7-88a93aa8bba9",
            "recording_id": REC_ID,
            "layer": "transcript",
            "start_s": start,
            "end_s": start + 0.5,
            "label": text,
            "speaker_id": speaker,
        },
        "words": [],
    }


class Transcript:
    """Fake transcript endpoint: `pages` maps a cursor (None for the first page) to (items, next cursor)."""

    def __init__(self, pages):
        self.pages = pages
        self.queries = []

    async def __call__(self, request):
        self.queries.append(dict(request.query))
        items, next_cursor = self.pages[request.query.get("cursor")]
        return web.json_response({"items": items, "next_cursor": next_cursor})


def one_page(*items):
    return Transcript({None: (list(items), None)})


TALK = (
    segment(6.4, "Hello?"),
    segment(8.24, "Oh, hello.", SPEAKER_Y),
    segment(8.88, "I didn't know you were there.", SPEAKER_Y),
    segment(70.0, "Neither did I."),
)


def transcribe(done, transcript, call=None, **kw):
    oa = OpenAudio([done])
    call = call or (lambda t: t.transcribe_audio(**text_ctx(**kw)))
    text, _ = run(oa, call, routes={TRANSCRIPT: transcript})
    return text


def test_transcribe_returns_every_segment_with_its_time_and_speaker():
    transcript = one_page(*TALK)
    text = transcribe(transcribed(), transcript)
    assert (
        "[0:06] Speaker 1: Hello?\n"
        "[0:08] Speaker 2: Oh, hello.\n"
        "[0:08] Speaker 2: I didn't know you were there.\n"
        "[1:10] Speaker 1: Neither did I."
    ) in text
    assert transcript.queries == [{"limit": "200"}]


def test_the_cut_off_preview_in_the_summary_is_not_repeated():
    text = transcribe(transcribed(), one_page(*TALK))
    assert f"2 s of overlapping speech. {STATS}." in text
    assert "Neither d..." not in text and text.count("Oh, hello.") == 1


def test_later_pages_are_read_and_speakers_keep_their_numbers():
    transcript = Transcript(
        {
            None: ([segment(1.0, "one")], "c 2&x"),
            "c 2&x": ([segment(2.0, "two", SPEAKER_Y)], "c3"),
            "c3": ([segment(3.0, "three")], None),
        }
    )
    text = transcribe(transcribed(), transcript)
    assert (
        "[0:01] Speaker 1: one\n[0:02] Speaker 2: two\n[0:03] Speaker 1: three" in text
    )
    assert [q.get("cursor") for q in transcript.queries] == [None, "c 2&x", "c3"]
    assert "cut" not in text


def test_a_long_transcript_is_cut_at_a_whole_line_and_stops_reading():
    words = "these are quite a few words in one line of a long meeting"
    items = [segment(i, f"{words} {i}") for i in range(200)]
    transcript = Transcript({None: (items, "more"), "more": (items, None)})
    text = transcribe(transcribed(), transcript)
    lines = text.splitlines()
    assert len(text) < 6500 and "cut" in lines[-1]
    assert lines[-2].startswith("[") and words in lines[-2]
    assert lines[-2].split()[-1].isdigit()
    assert len(transcript.queries) == 1


def test_the_number_of_pages_read_is_bounded():
    class Endless(Transcript):
        async def __call__(self, request):
            self.queries.append(dict(request.query))
            return web.json_response(
                {
                    "items": [segment(1.0, "x")],
                    "next_cursor": f"c{len(self.queries)}",
                }
            )

    transcript = Endless({})
    text = transcribe(transcribed(), transcript)
    assert len(transcript.queries) == 10 and "cut" in text.splitlines()[-1]


def test_a_transcript_page_over_the_byte_limit_is_refused():
    huge = one_page(segment(1.0, "x" * (5 * 1024 * 1024)))
    text = transcribe(transcribed(), huge)
    assert "too large" in text and "xxxx" not in text


def test_one_very_long_segment_is_still_shown_up_to_the_limit():
    text = transcribe(transcribed(), one_page(segment(1.0, "word " * 3000)))
    assert "[0:01] Speaker 1: word word" in text
    assert len(text) < 6500 and "cut" in text.splitlines()[-1]


def test_a_recording_id_that_is_not_a_uuid_is_never_put_in_an_address():
    transcript = one_page(*TALK)
    oa = OpenAudio([transcribed(rec_id="../../jobs")])
    text, gw = run(
        oa, lambda t: t.transcribe_audio(**text_ctx()), routes={TRANSCRIPT: transcript}
    )
    assert "did not understand" in text
    assert [path for _, path, _ in gw.requests] == ["/v1/jobs", POLL[1]]


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"items": "no"},
        {"items": [{"annotation": None}]},
        {"items": [{"annotation": {"start_s": "soon", "label": "hi"}}]},
    ],
)
def test_a_malformed_transcript_is_a_sentence(body):
    async def answer(request):
        return web.json_response(body)

    text = transcribe(transcribed(), answer)
    assert "did not understand" in text and "Traceback" not in text


def test_a_transcript_that_is_gone_is_a_sentence_without_the_preview():
    async def gone(request):
        return web.json_response({"detail": "gone", "code": "x"}, status=404)

    text = transcribe(transcribed(), gone)
    assert "transcript" in text.lower() and "Oh, hello." not in text


def test_a_recording_with_no_speech_gives_just_the_counts():
    done = transcribed(summary="Transcribed 0 segments, 0 words with openai/whisper.")
    text = transcribe(done, one_page())
    assert text == "Transcribed 0 segments, 0 words with openai/whisper."


def test_the_status_line_does_not_carry_the_whole_transcript():
    emitter = Emitter()
    text = transcribe(transcribed(), one_page(*TALK), __event_emitter__=emitter)
    assert "Neither did I." in text
    emitter.assert_ends_done()
    assert all(len(e["data"]["description"]) < 120 for e in emitter.events)


def who(transcript, summary="Found 2 speakers in 13 turns."):
    report = output(OUT_A, "speakers.txt", kind="report", fmt="txt", media="text/plain")
    done = transcribed(summary=summary, operation="diarize", outputs=[report])
    oa = OpenAudio([done], outputs={OUT_A: b"SPEAKER_00 0.0-5.0\n"})
    text, _ = run(
        oa, lambda t: t.who_spoke_when(**text_ctx()), routes={TRANSCRIPT: transcript}
    )
    return text


def test_who_spoke_when_shows_the_words_when_a_transcript_exists():
    text = who(one_page(*TALK))
    assert text.startswith("Found 2 speakers in 13 turns.")
    assert "[0:08] Speaker 2: Oh, hello." in text and "SPEAKER_00" not in text


@pytest.mark.parametrize(
    "items",
    [[], [segment(1.0, "hi", speaker=None)]],
    ids=["no transcript", "transcript without speakers"],
)
def test_who_spoke_when_keeps_the_report_without_a_usable_transcript(items):
    text = who(one_page(*items))
    assert "SPEAKER_00 0.0-5.0" in text and "Speaker 1" not in text


def test_who_spoke_when_keeps_the_report_when_the_transcript_cannot_be_read():
    async def conflict(request):
        return web.json_response({"detail": "no", "code": "x"}, status=409)

    assert "SPEAKER_00 0.0-5.0" in who(conflict)


def test_a_segment_without_a_speaker_is_marked_unknown():
    text = transcribe(
        transcribed(),
        one_page(segment(1.0, "hi"), segment(2.0, "who", speaker=None)),
    )
    assert "[0:01] Speaker 1: hi\n[0:02] Unknown speaker: who" in text
