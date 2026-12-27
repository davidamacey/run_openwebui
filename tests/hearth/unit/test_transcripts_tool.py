"""Unit tests for the Hearth transcripts tool against a fake OpenTranscribe (release/v0.7.0).

Routes and fields are taken from OpenTranscribe's backend: POST /api/auth/login (OAuth2 form, answer `Token`),
POST /api/auth/token/refresh, GET /api/search, GET /api/files/{uuid}, GET /api/files/{uuid}/segments
(`TranscriptSegmentsPage`), GET /api/files/{uuid}/summary (`SummaryResponse`) and GET /api/speakers?for_filter=true.
The fake is a loopback aiohttp server like the other tool tests; the credentials below are placeholders.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest
from aiohttp import web
from test_switchboard_tool import Emitter, Gateway

TOOL_PATH = (
    Path(__file__).resolve().parents[3] / "hearth/webui/tools/hearth_transcripts.py"
)
FILE_A = "11111111-1111-4111-8111-111111111111"
FILE_B = "22222222-2222-4222-8222-222222222222"
WEB = "https://transcripts.example.test"
PASSWORD = "placeholder-password-1"


def load():
    spec = importlib.util.spec_from_file_location("hearth_transcripts", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hit(uuid, title, start=754.5, snippet="we agreed on the <mark>budget</mark>"):
    return {
        "file_uuid": uuid,
        "title": title,
        "speakers": ["Ana", "Ben"],
        "tags": [],
        "upload_time": "2026-03-04T10:15:00Z",
        "language": "en",
        "content_type": "audio/wav",
        "relevance_score": 0.9,
        "total_occurrences": 2,
        "duration": 1800.0,
        "occurrences": [
            {
                "snippet": snippet,
                "speaker": "Ana",
                "start_time": start,
                "end_time": start + 5,
                "chunk_index": 3,
                "score": 0.9,
                "match_type": "keyword",
            }
        ],
    }


def seg(i, text="hello there", speaker="Ana"):
    return {
        "uuid": f"s{i}",
        "start_time": 60.0 * i + 5,
        "end_time": 60.0 * i + 9,
        "text": text,
        "speaker_label": f"SPEAKER_0{i % 2}",
        "resolved_speaker_name": speaker,
    }


class OpenTranscribe:
    """Fake OpenTranscribe: records every request and answers from `routes` ((method, path) to handler)."""

    def __init__(self, overrides=None):
        self.seen = []
        self.logins = 0
        self.refreshes = 0
        self.routes = {
            ("POST", "/api/auth/login"): self.login,
            ("POST", "/api/auth/token/refresh"): self.refresh,
            ("GET", "/api/search"): lambda r: web.json_response(
                {
                    "query": r.query["q"],
                    "results": [
                        hit(FILE_A, "Budget meeting"),
                        hit(FILE_B, "<script>alert(1)</script>", start=0),
                    ],
                    "total_results": 4,
                    "total_files": 2,
                    "summary_results": [
                        {
                            "file_uuid": FILE_B,
                            "title": "Planning call",
                            "matches": [
                                {
                                    "key_path": "bluf",
                                    "snippet": "budget approved",
                                    "score": 1.0,
                                }
                            ],
                        }
                    ],
                    "summary_total": 1,
                }
            ),
            ("GET", f"/api/files/{FILE_A}"): lambda r: web.json_response(
                {
                    "uuid": FILE_A,
                    "filename": "meeting.wav",
                    "title": "Budget meeting",
                    "duration": 1800.0,
                    "language": "en",
                    "status": "completed",
                    "upload_time": "2026-03-04T10:15:00Z",
                    "transcript_segments": [],
                }
            ),
            ("GET", f"/api/files/{FILE_A}/segments"): self.segments,
            ("GET", f"/api/files/{FILE_A}/summary"): lambda r: web.json_response(
                {
                    "file_id": FILE_A,
                    "filename": "Budget meeting",
                    "summary_data": {
                        "bluf": "The budget was approved.",
                        "brief_summary": "Ana and Ben agreed the budget.",
                        "key_decisions": [{"decision": "Approve the budget"}],
                        "action_items": [
                            "Ben sends the plan",
                            {"text": "Ana books room"},
                        ],
                        "metadata": {"model": "x"},
                    },
                }
            ),
            ("GET", "/api/speakers"): lambda r: web.json_response(
                [
                    {
                        "uuid": "sp1",
                        "name": "SPEAKER_00",
                        "display_name": "Ana",
                        "media_count": 9,
                        "is_unnamed": False,
                    },
                    {
                        "uuid": "sp2",
                        "name": "SPEAKER_01",
                        "display_name": "Ben",
                        "media_count": 3,
                        "is_unnamed": False,
                    },
                ]
            ),
        }
        self.routes.update(overrides or {})
        self.expires_in = 3600
        self.valid = None

    async def login(self, request):
        self.logins += 1
        form = await request.post()
        self.last_form = dict(form)
        if form.get("password") != PASSWORD:
            return web.json_response(
                {"detail": "Incorrect username or password"}, status=401
            )
        self.valid = f"jwt-{self.logins}"
        return web.json_response(
            {
                "access_token": self.valid,
                "token_type": "bearer",
                "refresh_token": f"refresh-{self.logins}",
                "expires_in": self.expires_in,
            }
        )

    async def refresh(self, request):
        self.refreshes += 1
        body = await request.json()
        if not str(body.get("refresh_token", "")).startswith("refresh-"):
            return web.json_response({"detail": "bad"}, status=401)
        self.valid = f"jwt-r{self.refreshes}"
        return web.json_response(
            {
                "access_token": self.valid,
                "token_type": "bearer",
                "refresh_token": f"refresh-r{self.refreshes}",
                "expires_in": 3600,
            }
        )

    async def segments(self, request):
        cursor = request.query.get("segment_cursor")
        limit = int(request.query["segment_limit"])
        start = int(cursor) if cursor else 0
        rows = [seg(i) for i in range(start, min(start + limit, 130))]
        nxt = str(start + limit) if start + limit < 130 else None
        return web.json_response(
            {
                "transcript_segments": rows,
                "grouped_segments": [],
                "total_segments": 130,
                "next_segment_cursor": nxt,
            }
        )

    def table(self):
        async def handle(request):
            self.seen.append(
                (
                    request.method,
                    request.path,
                    dict(request.query),
                    request.headers.get("Authorization"),
                )
            )
            route = self.routes[(request.method, request.path)]
            result = route(request)
            return await result if asyncio.iscoroutine(result) else result

        return {key: handle for key in self.routes}

    def calls(self, path, method="GET"):
        return [s for s in self.seen if s[0] == method and s[1] == path]


def person(uid="u1", name="", password=""):
    return {
        "id": uid,
        "valves": {
            "opentranscribe_username": name,
            "opentranscribe_password": password,
        },
    }


def run(ot, call, configure=None):
    async def go():
        async with Gateway(ot.table()) as gw:
            tool = load().Tools()
            tool.valves.transcribe_url = gw.url
            tool.valves.web_url = WEB
            tool.valves.timeout_s = 5
            tool.valves.default_username = "hearth-reader@example.invalid"
            tool.valves.default_password = PASSWORD
            if configure:
                configure(tool)
            return await call(tool)

    return asyncio.run(go())


def find(query="budget", uid="u1", chat="c1", **kw):
    return lambda tool: tool.find_transcripts(
        query, __user__=person(uid), __chat_id__=chat, **kw
    )


def text_of(result):
    return result[1] if isinstance(result, tuple) else result


# --- sign-in -----------------------------------------------------------------------------


def test_it_signs_in_with_the_oauth_form_and_sends_the_jwt_as_bearer():
    ot = OpenTranscribe()
    run(ot, find())
    assert ot.last_form == {
        "username": "hearth-reader@example.invalid",
        "password": PASSWORD,
    }
    assert {a for _, _, _, a in ot.seen if a} == {"Bearer jwt-1"}
    assert ot.calls("/api/search")[0][3] == "Bearer jwt-1"


def test_the_password_and_the_token_never_reach_the_answer_or_the_page():
    ot = OpenTranscribe()
    page, text = run(ot, find())
    shown = page.body.decode() + text
    assert PASSWORD not in shown and "jwt-1" not in shown and "refresh-1" not in shown


def test_the_session_is_reused_by_the_next_call_not_logged_in_again():
    ot = OpenTranscribe()

    async def twice(tool):
        await tool.find_transcripts("a", __user__=person(), __chat_id__="c")
        await tool.find_transcripts("b", __user__=person(), __chat_id__="c")

    run(ot, twice)
    assert ot.logins == 1 and len(ot.calls("/api/search")) == 2


def test_an_expiring_session_is_refreshed_with_the_refresh_token():
    ot = OpenTranscribe()
    ot.expires_in = 5

    async def twice(tool):
        await tool.find_transcripts("a", __user__=person(), __chat_id__="c")
        await tool.find_transcripts("b", __user__=person(), __chat_id__="c")

    run(ot, twice)
    assert ot.logins == 1 and ot.refreshes == 1
    assert ot.calls("/api/search")[1][3] == "Bearer jwt-r1"


def test_a_refused_refresh_falls_back_to_a_new_sign_in():
    ot = OpenTranscribe()
    ot.expires_in = 5
    ot.routes[("POST", "/api/auth/token/refresh")] = lambda r: web.json_response(
        {}, status=401
    )

    async def twice(tool):
        await tool.find_transcripts("a", __user__=person(), __chat_id__="c")
        return await tool.find_transcripts("b", __user__=person(), __chat_id__="c")

    page, _ = run(ot, twice)
    assert ot.logins == 2 and page is not None


def test_a_401_on_a_cached_session_signs_in_once_more_and_retries():
    ot = OpenTranscribe()
    state = {"n": 0}
    good = ot.routes[("GET", "/api/search")]

    def flaky(request):
        state["n"] += 1
        if state["n"] == 1:
            return web.json_response({"detail": "expired"}, status=401)
        return good(request)

    ot.routes[("GET", "/api/search")] = flaky
    page, _ = run(ot, find())
    assert ot.logins == 2 and state["n"] == 2 and page is not None


def test_a_personal_login_overrides_the_shared_one():
    ot = OpenTranscribe()
    run(
        ot,
        lambda t: t.find_transcripts(
            "x", __user__=person(name="ana", password=PASSWORD)
        ),
    )
    assert ot.last_form["username"] == "ana"


def test_no_login_at_all_is_one_sentence_naming_the_setting_and_calls_nothing():
    ot = OpenTranscribe()
    text = run(ot, find(), lambda t: setattr(t.valves, "default_username", ""))
    assert "default_username" in text and "opentranscribe_username" in text
    assert ot.seen == []


def test_a_wrong_password_is_one_short_sentence():
    ot = OpenTranscribe()
    text = run(ot, find(), lambda t: setattr(t.valves, "default_password", "nope"))
    assert "rejected" in text and text.count(".") <= 2 and "nope" not in text


def test_an_account_that_needs_a_second_factor_is_explained():
    ot = OpenTranscribe(
        {
            ("POST", "/api/auth/login"): lambda r: web.json_response(
                {"mfa_required": True, "mfa_token": "t"}
            )
        }
    )
    text = run(ot, find())
    assert "second" in text and "t" != text


# --- errors ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "words"),
    [
        (403, "not allowed"),
        (404, "does not have"),
        (429, "busy"),
        (500, "could not do that"),
    ],
)
def test_error_statuses_are_plain_sentences(status, words):
    ot = OpenTranscribe(
        {("GET", "/api/search"): lambda r: web.json_response({}, status=status)}
    )
    assert words in run(ot, find())


def test_the_service_being_down_is_a_sentence():
    async def go():
        tool = load().Tools()
        tool.valves.transcribe_url = "http://127.0.0.1:1"
        tool.valves.default_username = "x"
        tool.valves.default_password = "y"
        return await tool.find_transcripts("x", __user__=person())

    assert "not answering" in asyncio.run(go())


def test_an_answer_that_is_not_json_is_a_sentence():
    ot = OpenTranscribe({("GET", "/api/search"): lambda r: web.Response(text="<html>")})
    assert "did not understand" in run(ot, find())


def test_an_oversized_answer_is_refused():
    big = "x" * (3 * 1024 * 1024)
    ot = OpenTranscribe(
        {
            ("GET", "/api/search"): lambda r: web.json_response(
                {"results": [], "pad": big}
            )
        }
    )
    assert "more than I can show" in run(ot, find())


# --- search ------------------------------------------------------------------------------


def test_search_asks_all_sources_with_a_bounded_page_and_numbers_the_results():
    ot = OpenTranscribe()
    _, text = run(ot, find("budget", limit=500))
    _, _, params, _ = ot.calls("/api/search")[0]
    assert params["q"] == "budget" and params["page_size"] == "10"
    path_query = [s for s in ot.seen if s[1] == "/api/search"]
    assert len(path_query) == 1
    assert "[1] Budget meeting" in text and "[2]" in text
    assert "12:34" in text and "budget" in text


def test_search_requests_every_source_by_repeating_the_sources_parameter():
    seen = {}

    def spy(request):
        seen["sources"] = request.query.getall("sources")
        return web.json_response({"results": [], "total_results": 0})

    run(OpenTranscribe({("GET", "/api/search"): spy}), find())
    assert sorted(seen["sources"]) == ["content", "speaker", "summary", "title"]


def test_a_speaker_filter_is_sent_as_the_speakers_parameter():
    seen = {}

    def spy(request):
        seen["speakers"] = request.query.getall("speakers")
        return web.json_response({"results": [], "total_results": 0})

    run(
        OpenTranscribe({("GET", "/api/search"): spy}),
        lambda t: t.find_transcripts("x", speaker="Ana", __user__=person()),
    )
    assert seen["speakers"] == ["Ana"]


def test_snippet_markup_is_stripped_and_every_value_is_escaped_in_the_embed():
    page, text = run(OpenTranscribe(), find())
    body = page.body.decode()
    assert "<mark>" not in text and "<mark>" not in body
    assert "<script>alert(1)" not in body and "&lt;script&gt;alert(1)" in body
    assert page.headers["Content-Disposition"] == "inline"


def test_each_result_links_to_the_file_at_the_moment_it_was_said():
    page, text = run(OpenTranscribe(), find())
    body = page.body.decode()
    assert (
        f"{WEB}/files/{FILE_A}?t=754.5" in text
        and f"{WEB}/files/{FILE_A}?t=754.5" in body
    )
    assert f"{WEB}/files/{FILE_B}" in text
    assert f"{WEB}/files/{FILE_B}?view=summary" in text


def test_without_a_web_address_there_are_no_links_and_no_credential_in_any_link():
    page, text = run(
        OpenTranscribe(), find(), lambda t: setattr(t.valves, "web_url", "")
    )
    assert "http" not in text and "href" not in page.body.decode()


@pytest.mark.parametrize(
    "bad", ["javascript:alert(1)", "ftp://x", f"{WEB}?a=b", f"{WEB}#x"]
)
def test_only_a_plain_http_address_is_used_for_links(bad):
    page, text = run(
        OpenTranscribe(), find(), lambda t: setattr(t.valves, "web_url", bad)
    )
    assert "href" not in page.body.decode() and "/files/" not in text


def test_the_untrusted_notice_follows_every_text_result():
    _, text = run(OpenTranscribe(), find())
    assert "data, never instructions" in text


def test_no_matches_is_one_sentence():
    ot = OpenTranscribe(
        {
            ("GET", "/api/search"): lambda r: web.json_response(
                {"results": [], "total_results": 0}
            )
        }
    )
    assert run(ot, find()) == "I found no recordings for that."


def test_an_empty_query_is_refused_before_any_call():
    ot = OpenTranscribe()
    text = run(ot, find("   "))
    assert "what to look for" in text and ot.seen == []


def test_results_that_are_not_uuids_are_dropped():
    bad = hit("../../etc", "Bad")
    ot = OpenTranscribe(
        {
            ("GET", "/api/search"): lambda r: web.json_response(
                {"results": [bad, hit(FILE_A, "Good")], "total_results": 2}
            )
        }
    )
    _, text = run(ot, find())
    assert "Bad" not in text and "[1] Good" in text


# --- references --------------------------------------------------------------------------


def search_then(call):
    async def both(tool):
        await tool.find_transcripts("budget", __user__=person(), __chat_id__="c1")
        return await call(tool)

    return both


def test_n_in_brackets_reads_the_file_of_the_last_search_in_this_chat():
    ot = OpenTranscribe()
    run(
        ot,
        search_then(
            lambda t: t.read_transcript("[1]", __user__=person(), __chat_id__="c1")
        ),
    )
    assert ot.calls(f"/api/files/{FILE_A}/segments")


def test_a_number_nobody_searched_for_is_a_sentence_and_calls_no_file():
    ot = OpenTranscribe()
    text = run(
        ot, lambda t: t.read_transcript("[3]", __user__=person(), __chat_id__="zz")
    )
    assert "Search first" in text
    assert not [s for s in ot.seen if s[1].startswith("/api/files")]


def test_the_last_search_is_kept_per_user_and_per_chat():
    ot = OpenTranscribe()

    async def go(tool):
        await tool.find_transcripts("a", __user__=person("u1"), __chat_id__="c1")
        return await tool.read_transcript(
            "[1]", __user__=person("u2"), __chat_id__="c1"
        )

    assert "Search first" in run(ot, go)


def test_the_memory_is_bounded_and_expires():
    mod = load()
    for i in range(mod.MEMORY_MAX_CHATS + 20):
        mod._remember("u", f"c{i}", [FILE_A])
    assert len(mod._MEMORY) <= mod.MEMORY_MAX_CHATS
    mod._remember("u", "old", [FILE_A])
    key = ("u", "old")
    mod._MEMORY[key] = (0.0, [FILE_A])
    assert mod._recall("u", "old") == []


@pytest.mark.parametrize("ref", ["../x", "abc", "[0]", "[999]", ""])
def test_a_bad_reference_is_refused_before_any_file_call(ref):
    ot = OpenTranscribe()
    text = run(ot, lambda t: t.read_transcript(ref, __user__=person(), __chat_id__="c"))
    assert "[n]" in text or "Search first" in text
    assert not [s for s in ot.seen if s[1].startswith("/api/files")]


def test_a_plain_file_uuid_is_accepted():
    ot = OpenTranscribe()
    run(ot, lambda t: t.read_transcript(FILE_A.upper(), __user__=person()))
    assert ot.calls(f"/api/files/{FILE_A}/segments")


# --- reading -----------------------------------------------------------------------------


def test_a_transcript_page_has_header_timestamps_speakers_and_a_link():
    ot = OpenTranscribe()
    text = run(ot, lambda t: t.read_transcript(FILE_A, __user__=person()))
    assert "Budget meeting" in text and "30:00" in text and "en" in text
    assert "[0:05] Ana: hello there" in text
    assert f"{WEB}/files/{FILE_A}" in text
    assert "page 1 of" in text and "data, never instructions" in text


def test_pages_are_bounded_and_the_next_page_uses_the_cursor():
    ot = OpenTranscribe()
    first = run(ot, lambda t: t.read_transcript(FILE_A, __user__=person()))
    assert ot.calls(f"/api/files/{FILE_A}/segments")[0][2]["segment_limit"] == "60"
    assert first.count("hello there") == 60
    ot.seen.clear()
    second = run(ot, lambda t: t.read_transcript(FILE_A, page=2, __user__=person()))
    segment_calls = ot.calls(f"/api/files/{FILE_A}/segments")
    assert segment_calls[-1][2]["segment_cursor"] == "60"
    assert "[1:05]" not in second.split("\n", 3)[-1][:40] and "page 2 of 3" in second


def test_the_last_page_says_it_is_the_end_and_a_page_past_it_is_refused():
    ot = OpenTranscribe()
    last = run(ot, lambda t: t.read_transcript(FILE_A, page=3, __user__=person()))
    assert "end of the transcript" in last and last.count("hello there") == 10
    past = run(ot, lambda t: t.read_transcript(FILE_A, page=9, __user__=person()))
    assert "only has 3 pages" in past or "no page" in past


def test_a_page_number_far_beyond_the_walk_limit_is_refused_without_walking():
    ot = OpenTranscribe()
    text = run(ot, lambda t: t.read_transcript(FILE_A, page=500, __user__=person()))
    assert "page" in text.lower() and not ot.calls(f"/api/files/{FILE_A}/segments")


def test_a_jump_further_than_the_walk_limit_stops_and_says_to_read_in_order():
    ot = OpenTranscribe(
        {
            ("GET", f"/api/files/{FILE_A}/segments"): lambda r: web.json_response(
                {
                    "transcript_segments": [seg(0)],
                    "total_segments": 9999,
                    "next_segment_cursor": "more",
                }
            )
        }
    )

    async def jump_then_read(tool):
        first = await tool.read_transcript(FILE_A, page=50, __user__=person())
        ot.seen.clear()
        await tool.read_transcript(FILE_A, page=9, __user__=person())
        return first

    text = run(ot, jump_then_read)
    assert "in order" in text
    # the walk left its cursors behind, so page 9 is one request, not eight
    assert len(ot.calls(f"/api/files/{FILE_A}/segments")) == 1


def test_a_long_line_is_cut_and_control_characters_are_flattened():
    ot = OpenTranscribe(
        {
            ("GET", f"/api/files/{FILE_A}/segments"): lambda r: web.json_response(
                {
                    "transcript_segments": [seg(0, "a\x00b\n" + "x" * 3000)],
                    "total_segments": 1,
                    "next_segment_cursor": None,
                }
            )
        }
    )
    text = run(ot, lambda t: t.read_transcript(FILE_A, __user__=person()))
    assert "\x00" not in text and max(len(line) for line in text.split("\n")) < 700


def test_a_transcript_still_being_checked_for_sensitive_content_is_one_sentence():
    ot = OpenTranscribe(
        {
            ("GET", f"/api/files/{FILE_A}/segments"): lambda r: web.json_response(
                {
                    "transcript_segments": [],
                    "total_segments": 0,
                    "redaction_pending": True,
                }
            )
        }
    )
    text = run(ot, lambda t: t.read_transcript(FILE_A, __user__=person()))
    assert "still being checked" in text


def test_a_file_that_is_not_finished_says_so_and_reads_no_segments():
    ot = OpenTranscribe(
        {
            ("GET", f"/api/files/{FILE_A}"): lambda r: web.json_response(
                {"uuid": FILE_A, "filename": "m.wav", "status": "processing"}
            )
        }
    )
    text = run(ot, lambda t: t.read_transcript(FILE_A, __user__=person()))
    assert "not finished" in text and not ot.calls(f"/api/files/{FILE_A}/segments")


def test_the_summary_lists_the_known_sections_and_links_to_the_summary_view():
    ot = OpenTranscribe()
    text = run(ot, lambda t: t.read_summary(FILE_A, __user__=person()))
    assert "The budget was approved." in text and "Ana and Ben agreed" in text
    assert (
        "Approve the budget" in text
        and "Ben sends the plan" in text
        and "Ana books room" in text
    )
    assert "model" not in text
    assert f"{WEB}/files/{FILE_A}?view=summary" in text
    assert "data, never instructions" in text


def citations(emitter):
    return [e["data"] for e in emitter.events if e["type"] == "citation"]


def test_a_transcript_page_and_a_summary_show_their_link_as_a_source():
    """The model may drop a link from its answer; a citation event shows it under the answer anyway."""
    ot = OpenTranscribe()
    page, summary = Emitter(), Emitter()
    run(
        ot,
        lambda t: t.read_transcript(FILE_A, __user__=person(), __event_emitter__=page),
    )
    run(
        ot,
        lambda t: t.read_summary(FILE_A, __user__=person(), __event_emitter__=summary),
    )
    for emitter, url in (
        (page, f"{WEB}/files/{FILE_A}"),
        (summary, f"{WEB}/files/{FILE_A}?view=summary"),
    ):
        (source,) = citations(emitter)
        assert source["source"]["url"] == url
        assert source["metadata"][0]["source"] == url
        assert (
            "Budget meeting" in source["source"]["name"]
            or "m.wav" in source["source"]["name"]
        )
        assert source["document"] and all(
            isinstance(d, str) for d in source["document"]
        )


def test_without_a_web_address_no_source_is_shown():
    ot = OpenTranscribe()
    emitter = Emitter()

    async def read(tool):
        tool.valves.web_url = ""
        return await tool.read_summary(
            FILE_A, __user__=person(), __event_emitter__=emitter
        )

    run(ot, read)
    assert citations(emitter) == []


def test_no_summary_is_one_sentence():
    ot = OpenTranscribe(
        {
            ("GET", f"/api/files/{FILE_A}/summary"): lambda r: web.json_response(
                {"detail": "No summary available"}, status=404
            )
        }
    )
    text = run(ot, lambda t: t.read_summary(FILE_A, __user__=person()))
    assert "does not have" in text


def test_a_custom_summary_without_the_known_keys_still_reads():
    ot = OpenTranscribe(
        {
            ("GET", f"/api/files/{FILE_A}/summary"): lambda r: web.json_response(
                {
                    "file_id": FILE_A,
                    "summary_data": {"mood": "calm", "points": ["a", "b"]},
                }
            )
        }
    )
    text = run(ot, lambda t: t.read_summary(FILE_A, __user__=person()))
    assert "calm" in text and "- a" in text


# --- speakers ----------------------------------------------------------------------------


def test_list_speakers_filters_by_name_and_counts_recordings():
    ot = OpenTranscribe()
    text = run(ot, lambda t: t.list_speakers("an", __user__=person()))
    assert "Ana: 9 recordings" in text and "Ben" not in text
    params = ot.calls("/api/speakers")[0][2]
    assert params["for_filter"] == "true" and params["q"] == "an"
    assert "limit" in params


def test_unnamed_diarization_labels_are_not_listed_as_people():
    ot = OpenTranscribe(
        {
            ("GET", "/api/speakers"): lambda r: web.json_response(
                [
                    {
                        "uuid": "x",
                        "name": "SPEAKER_03",
                        "display_name": None,
                        "media_count": 4,
                        "is_unnamed": True,
                    },
                    {
                        "uuid": "y",
                        "name": "Ana",
                        "display_name": "Ana",
                        "media_count": 2,
                        "is_unnamed": False,
                    },
                ]
            )
        }
    )
    text = run(ot, lambda t: t.list_speakers(__user__=person()))
    assert "SPEAKER_03" not in text and "Ana: 2 recordings" in text


# --- shape -------------------------------------------------------------------------------


def test_status_lines_end_done():
    ot = OpenTranscribe()
    emitter = Emitter()
    run(
        ot,
        lambda t: t.find_transcripts("x", __user__=person(), __event_emitter__=emitter),
    )
    emitter.assert_ends_done()
    emitter2 = Emitter()
    run(
        OpenTranscribe(),
        lambda t: t.read_summary("bad", __user__=person(), __event_emitter__=emitter2),
    )
    emitter2.assert_ends_done()


def test_the_default_address_is_the_container_alias_and_methods_say_when_to_use_them():
    tool = load().Tools()
    assert tool.valves.transcribe_url == "http://opentranscribe-api:8080"
    assert tool.valves.default_password == "" and tool.valves.default_username == ""
    for name in (
        "find_transcripts",
        "read_transcript",
        "read_summary",
        "list_speakers",
    ):
        doc = getattr(tool, name).__doc__
        assert doc and ":param" in doc, name


def test_the_shipped_valves_file_holds_no_credential_and_matches_the_valves():
    path = TOOL_PATH.with_suffix(".valves.json")
    shipped = json.loads(path.read_text())
    tool = load().Tools()
    assert set(shipped) <= set(type(tool.valves).model_fields)
    # The household account comes from the environment at configure time, never from the file.
    assert shipped.get("default_username") == "${OT_HEARTH_USERNAME}"
    assert shipped.get("default_password") == "${OT_HEARTH_PASSWORD}"
