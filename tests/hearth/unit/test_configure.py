"""Unit tests for scripts/hearth_configure.py (no network: a fake opener stands in for urllib)."""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CLONE = Path(os.environ.get("HEARTH_WEBUI_REPO", "/mnt/nvm/repos/open-webui"))

spec = importlib.util.spec_from_file_location(
    "hearth_configure", REPO / "scripts/hearth_configure.py"
)
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)

ENV = {"HEARTH_API_KEY": "sk-secret-123", "WEBUI_ADMIN_PASSWORD": "pw-secret-456"}


def clone_fields(relative: str, class_name: str) -> set[str]:
    """Field names of a pydantic class in the Open WebUI clone (read from source, not guessed)."""
    path = CLONE / "backend/open_webui" / relative
    assert path.is_file(), (
        f"Open WebUI clone not found at {path}; set HEARTH_WEBUI_REPO"
    )
    tree = ast.parse(path.read_text())
    cls = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.ClassDef) and n.name == class_name
    )
    return {n.target.id for n in cls.body if isinstance(n, ast.AnnAssign)}


def test_placeholder_is_replaced_everywhere():
    value = {
        "key": "${HEARTH_API_KEY}",
        "list": ["a-${HEARTH_API_KEY}", 3],
        "n": {"x": 1},
    }
    out = hc.substitute(value, ENV)
    assert out == {
        "key": "sk-secret-123",
        "list": ["a-sk-secret-123", 3],
        "n": {"x": 1},
    }


def test_unset_placeholder_is_an_error():
    with pytest.raises(hc.ConfigureError, match="HEARTH_API_KEY"):
        hc.substitute({"key": "${HEARTH_API_KEY}"}, {})


def test_merge_keeps_foreign_connections_and_replaces_ours():
    existing = [
        {"id": "my-comfy", "name": "mine"},
        {"id": "hearth-images", "name": "old"},
    ]
    ours = [{"id": "hearth-images", "name": "new"}]
    merged = hc.merge_connections(existing, ours)
    assert merged == [
        {"id": "my-comfy", "name": "mine"},
        {"id": "hearth-images", "name": "new"},
    ]


def test_merge_is_idempotent():
    ours = [{"id": "hearth-video", "name": "v"}]
    once = hc.merge_connections([{"id": "other"}], ours)
    assert hc.merge_connections(once, ours) == once


def test_mask_hides_secrets_and_key_fields():
    body = {
        "key": "sk-secret-123",
        "url": "http://x/?t=sk-secret-123",
        "n": [{"key": ""}],
    }
    shown = hc.mask(body, [ENV["HEARTH_API_KEY"]])
    assert shown["key"] == "***"
    assert "sk-secret-123" not in json.dumps(shown)
    assert shown["n"] == [{"key": ""}]
    assert hc.mask({"key": "not-in-the-list"}, [])["key"] == "***"


def test_images_and_videos_payload_fields_match_open_webui():
    images = hc.connections_payload(
        "images",
        {"ENABLE_IMAGE_GENERATION": False, "IMAGE_CONNECTIONS": []},
        {
            "ENABLE_IMAGE_GENERATION": True,
            "IMAGE_CONNECTIONS": [{"id": "hearth-images"}],
        },
    )
    videos = hc.connections_payload(
        "videos",
        {"ENABLE_VIDEO_GENERATION": False},
        {
            "ENABLE_VIDEO_GENERATION": True,
            "VIDEO_CONNECTIONS": [{"id": "hearth-video"}],
        },
    )
    assert set(images) <= clone_fields("routers/images.py", "ImagesConfig")
    assert set(videos) <= clone_fields("routers/videos.py", "VideosConfig")
    assert images["ENABLE_IMAGE_GENERATION"] is True
    assert videos["VIDEO_CONNECTIONS"] == [{"id": "hearth-video"}]


def test_permissions_switch_image_and_video_on_and_keep_the_rest():
    current = {
        "chat": {"file_upload": True},
        "features": {"image_generation": False, "notes": True},
    }
    out = hc.permissions_payload(current)
    assert out["features"] == {
        "image_generation": True,
        "video_generation": True,
        "notes": True,
    }
    assert out["chat"] == {"file_upload": True}
    assert current["features"]["image_generation"] is False  # input untouched
    allowed = clone_fields("routers/users.py", "FeaturesPermissions")
    assert {"image_generation", "video_generation"} <= allowed


def test_speech_payload_sets_both_engines_from_the_rendered_sections():
    """The keys are the renderer's (`default_model`), not ones this script invents."""
    current = {
        "tts": {"ENGINE": "", "VOICE": "alloy", "SPLIT_ON": "punctuation"},
        "stt": {"ENGINE": "", "WHISPER_MODEL": "base"},
    }
    speech = {"url": "http://speakers:8080/v1/", "key": "k", "default_model": "tts-x"}
    heard = {"url": "http://speakers:8080/v1", "key": "k", "default_model": "stt-x"}

    out = hc.speech_payload(current, speech, heard)

    assert (out["tts"]["ENGINE"], out["tts"]["MODEL"]) == ("openai", "tts-x")
    assert out["tts"]["OPENAI_API_BASE_URL"] == "http://speakers:8080/v1"
    assert out["tts"]["VOICE"] == "alloy"
    assert (out["stt"]["ENGINE"], out["stt"]["MODEL"]) == ("openai", "stt-x")
    assert out["stt"]["OPENAI_API_BASE_URL"] == "http://speakers:8080/v1"
    assert out["stt"]["WHISPER_MODEL"] == "base"
    assert set(out["tts"]) - {"ENGINE", "VOICE", "SPLIT_ON"} <= clone_fields(
        "routers/audio/__init__.py", "TTSConfigForm"
    )
    assert set(out["stt"]) <= clone_fields("routers/audio/__init__.py", "STTConfigForm")


def test_speech_payload_leaves_the_microphone_alone_without_transcription():
    current = {"tts": {}, "stt": {"ENGINE": ""}}
    speech = {"url": "http://speakers:8080/v1", "default_model": "tts-x"}
    assert hc.speech_payload(current, speech, None)["stt"] == {"ENGINE": ""}


def test_tool_form_has_public_read_grant_and_toolform_fields():
    source = (
        '"""\ntitle: Make images\ndescription: Draw a picture\n"""\nclass Tools: ...\n'
    )
    form = hc.tool_form("generate_image", source)
    assert form["name"] == "Make images"
    assert form["meta"]["description"] == "Draw a picture"
    assert form["access_grants"] == [
        {"principal_type": "user", "principal_id": "*", "permission": "read"}
    ]
    assert set(form) <= clone_fields("models/tools.py", "ToolForm")


def test_model_form_gets_a_grant_only_when_missing():
    assert hc.model_form({"id": "hearth"})["access_grants"] == [hc.PUBLIC_READ]
    assert hc.model_form({"id": "hearth", "access_grants": []})["access_grants"] == []


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_client(routes):
    calls = []

    def opener(request, timeout):
        assert timeout == hc.TIMEOUT_S
        key = (request.get_method(), request.full_url.removeprefix("http://webui"))
        calls.append((*key, json.loads(request.data) if request.data else None))
        result = routes[key]
        if isinstance(result, int):
            raise urllib.error.HTTPError(
                request.full_url, result, "x", {}, io.BytesIO(b'{"detail": "nope"}')
            )
        return FakeResponse(json.dumps(result).encode())

    return hc.Client("http://webui", opener), calls


def test_server_detail_is_reported_on_failure():
    client, _ = make_client({("POST", "/api/v1/auths/signin"): 401})
    with pytest.raises(hc.ConfigureError, match="401 nope"):
        client.sign_in("a@example.org", "pw")


def test_dry_run_prints_masked_changes_and_writes_nothing(tmp_path, caplog):
    gen = tmp_path / "hearth/generated"
    gen.mkdir(parents=True)
    (gen / "webui-connections.json").write_text(
        json.dumps(
            {
                "images": {
                    "IMAGE_CONNECTIONS": [
                        {"id": "hearth-images", "key": "${HEARTH_API_KEY}"}
                    ]
                }
            }
        )
    )
    client, calls = make_client(
        {("GET", "/api/v1/images/config"): {"IMAGE_CONNECTIONS": []}}
    )
    applier = hc.Applier(client, tmp_path, ENV, dry_run=True)
    with caplog.at_level("INFO", logger="hearth_configure"):
        applier.connections("images")
    assert [c[0] for c in calls] == ["GET"]
    assert "***" in caplog.text
    assert "sk-secret-123" not in caplog.text


def test_missing_input_files_are_skipped(tmp_path, caplog):
    client, calls = make_client({})
    applier = hc.Applier(client, tmp_path, ENV, dry_run=False)
    applier.connections("images")
    applier.speech()
    applier.tools()
    applier.models()
    assert calls == []
    assert "skipped" in caplog.text


def test_tool_is_created_then_updated_with_valves(tmp_path):
    folder = tmp_path / "hearth/webui/tools"
    folder.mkdir(parents=True)
    (folder / "t1.py").write_text("title: T\n")
    (folder / "t1.valves.json").write_text('{"api_key": "${HEARTH_API_KEY}"}')
    routes = {
        ("GET", "/api/v1/tools/id/t1"): 404,
        ("POST", "/api/v1/tools/create"): {},
        ("POST", "/api/v1/tools/id/t1/valves/update"): {},
    }
    client, calls = make_client(routes)
    hc.Applier(client, tmp_path, ENV, dry_run=False).tools()
    assert [c[:2] for c in calls] == [
        ("GET", "/api/v1/tools/id/t1"),
        ("POST", "/api/v1/tools/create"),
        ("POST", "/api/v1/tools/id/t1/valves/update"),
    ]
    assert calls[2][2] == {"api_key": "sk-secret-123"}


def test_test_user_is_created_once_as_a_plain_user(tmp_path):
    client, calls = make_client({("POST", "/api/v1/auths/add"): {"id": "u1"}})
    target = tmp_path / "test_user.env"

    hc.ensure_test_user(client, target)
    hc.ensure_test_user(client, target)

    assert len(calls) == 1
    method, path, body = calls[0]
    assert (method, path, body["role"]) == ("POST", "/api/v1/auths/add", "user")
    saved = dict(line.split("=", 1) for line in target.read_text().splitlines())
    assert saved["HEARTH_TEST_EMAIL"] == body["email"]
    assert saved["HEARTH_TEST_PASSWORD"] == body["password"]
    assert oct(target.stat().st_mode & 0o777) == "0o600"


def test_the_openspeakers_token_is_optional_and_becomes_empty():
    assert hc.substitute({"key": "${OPENSPEAKERS_API_TOKEN}"}, {}) == {"key": ""}
    with pytest.raises(hc.ConfigureError, match="HEARTH_API_KEY"):
        hc.substitute({"key": "${HEARTH_API_KEY}"}, {})
