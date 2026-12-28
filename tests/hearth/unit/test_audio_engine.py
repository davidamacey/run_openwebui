"""Speech to text on OpenTranscribe's shared audio engine (HEARTH_AUDIO_ENGINE=shared): registry, settings for Open
WebUI, the status feed, the overlay and `hearth.sh`. Every key here is made up."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import httpx
import pytest
import respx
import yaml
from conftest import AUTH, REGISTRY, SCHEMA
from fastapi.testclient import TestClient
from hearth_gateway.app import create_app
from hearth_gateway.registry import (
    RegistryError,
    apply_audio_engine,
    availability,
    load_registry,
    load_schema,
)
from hearth_gateway.render import webui_connections
from hearth_gateway.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
OVERLAY = ROOT / "compose" / "hearth-engine.yaml"
SHARED = {"HEARTH_AUDIO_ENGINE": "shared"}
ENGINE = "http://ot-engine:8710/v1"
SPEAK = "http://open_speakers-backend:8080/v1"
FAKE_KEY = "made-up-engine-key-7f3a"
PROFILES = ("one-card", "two-card", "home")

spec = importlib.util.spec_from_file_location(
    "hearth_configure_engine", ROOT / "scripts/hearth_configure.py"
)
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)


@pytest.fixture(autouse=True)
def _no_secret_files_of_this_machine(tmp_path, monkeypatch):
    """The default secret files are looked up beside ROOT; a test must never read the real ones."""
    monkeypatch.setattr(hc, "ROOT", tmp_path / "checkout")
    (tmp_path / "checkout").mkdir()


def rendered(data: dict, profile: str) -> dict:
    avail = availability(data, profile, {"HEARTH_MODELS_ROOT": "/nonexistent"})
    return webui_connections(data, profile, avail)


def test_without_the_switch_speech_to_text_stays_on_openspeakers(registry):
    for env in ({}, {"HEARTH_AUDIO_ENGINE": ""}):
        entry = apply_audio_engine(registry, env)["models"]["whisper-1"]
        assert entry["base_url"] == SPEAK
        assert entry["token_env"] == "OPENSPEAKERS_API_TOKEN"
    body = rendered(apply_audio_engine(registry, {}), "home")
    assert body["transcription"]["url"] == SPEAK
    assert body["transcription"]["key"] == "${OPENSPEAKERS_API_TOKEN}"


@pytest.mark.parametrize("profile", PROFILES)
def test_shared_engine_serves_speech_to_text_in_every_profile_with_its_own_key(
    registry, profile
):
    before = rendered(registry, profile)["speech"]
    data = apply_audio_engine(registry, SHARED)
    body = rendered(data, profile)

    assert body["transcription"] == {
        "engine": "openai",
        "url": ENGINE,
        "key": "${HEARTH_ENGINE_KEY}",
        "model_ids": ["whisper-1"],
        "default_model": "whisper-1",
    }
    # Spoken output stays with OpenSpeakers and its own key.
    assert body["speech"] == before
    if before:
        assert before["key"] == "${OPENSPEAKERS_API_TOKEN}"
        assert before["url"] == SPEAK


@pytest.mark.parametrize("profile", PROFILES)
def test_the_engines_memory_is_not_hearths(registry, profile):
    entry = apply_audio_engine(registry, SHARED)["models"]["whisper-1"]

    assert entry["placement"][profile] == {"gpu": None, "vram_mb": 0}
    assert "vram_gb" not in entry


def test_applying_the_switch_leaves_the_loaded_registry_alone(registry):
    apply_audio_engine(registry, SHARED)

    assert registry["models"]["whisper-1"]["base_url"] == SPEAK


def test_an_unknown_engine_choice_is_refused(registry):
    with pytest.raises(RegistryError, match="HEARTH_AUDIO_ENGINE"):
        apply_audio_engine(registry, {"HEARTH_AUDIO_ENGINE": "Shared "})


def test_the_registry_holds_no_key_only_the_name_of_one():
    data = load_registry(REGISTRY, load_schema(SCHEMA))

    entry = data["models"]["whisper-1"]["shared_engine"]
    assert entry["token_env"] == "HEARTH_ENGINE_KEY"
    assert "key" not in entry


@pytest.fixture
def engine_settings(stack):
    return Settings(
        **{**stack.__dict__, "audio_engine": "shared", "engine_key": FAKE_KEY}
    )


def mock_others() -> None:
    respx.get("http://hearth-swap:8080/running").respond(json={"running": []})
    for url in (
        "http://vllm-glimmer-gptq:8000/health",
        "http://docling:5001/health",
    ):
        respx.get(url).respond(200)
    for url in (
        "http://open_speakers-backend:8080/v1/status",
        "http://openaudio-api:8080/v1/status",
        "http://opensoundroom-api:8000/v1/status",
    ):
        respx.get(url).respond(json={"models": []})


def whisper(settings: Settings) -> dict:
    with TestClient(create_app(settings)) as client:
        body = client.get("/v1/hearth/status", headers=AUTH).json()
    return next(m for m in body["models"] if m["id"] == "whisper-1")


@pytest.mark.parametrize(
    ("status", "state", "available", "busy", "words"),
    [
        (200, "ready", True, False, None),
        (429, "ready", True, True, "busy"),
        (401, "unavailable", False, False, "refused Hearth's key (401)"),
        (403, "unavailable", False, False, "refused (403)"),
        (503, "unavailable", False, False, "answered 503"),
    ],
)
@respx.mock
def test_the_status_feed_says_why_the_engine_cannot_be_used(
    engine_settings, status, state, available, busy, words
):
    mock_others()
    listing = respx.get(f"{ENGINE}/models").respond(status)

    entry = whisper(engine_settings)

    assert (entry["state"], entry["available"], entry["busy"]) == (
        state,
        available,
        busy,
    )
    assert entry["reason"] is None if words is None else words in entry["reason"]
    assert listing.calls[0].request.headers["Authorization"] == f"Bearer {FAKE_KEY}"


@respx.mock
def test_an_engine_that_is_off_is_unavailable(engine_settings):
    mock_others()
    respx.get(f"{ENGINE}/models").mock(side_effect=httpx.ConnectError("off"))

    entry = whisper(engine_settings)

    assert entry["available"] is False and "not reachable" in entry["reason"]


@respx.mock
def test_without_a_key_the_engine_is_not_asked(engine_settings):
    mock_others()
    listing = respx.get(f"{ENGINE}/models").respond(200)

    entry = whisper(Settings(**{**engine_settings.__dict__, "engine_key": ""}))

    assert entry["available"] is False and "no key" in entry["reason"]
    assert not listing.called


def test_the_gateway_reads_the_key_from_its_secret_file(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text(f"{FAKE_KEY}\n")
    env = {"HEARTH_API_KEY": "k", **SHARED, "HEARTH_ENGINE_KEY_FILE": str(secret)}

    cfg = Settings.from_env(env)

    assert cfg.audio_engine == "shared"
    assert cfg.service_tokens["HEARTH_ENGINE_KEY"] == FAKE_KEY
    missing = Settings.from_env({**env, "HEARTH_ENGINE_KEY_FILE": f"{secret}.no"})
    assert missing.engine_key == ""


class RecordingClient:
    token = ""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def call(self, method, path, body=None):
        self.calls.append((method, path))
        return {"tts": {}, "stt": {}} if method == "GET" else None


def configure_root(tmp_path: Path, data: dict) -> Path:
    import json

    generated = tmp_path / "hearth" / "generated"
    generated.mkdir(parents=True)
    (generated / "webui-connections.json").write_text(
        json.dumps(rendered(data, "home"))
    )
    return tmp_path


def test_configure_reads_the_key_file_and_never_prints_the_key(
    registry, tmp_path, caplog
):
    secret = tmp_path / "secret"
    secret.write_text(f"{FAKE_KEY}\n")
    env = hc.with_secret_files({"HEARTH_ENGINE_KEY_FILE": str(secret)})
    root = configure_root(tmp_path, apply_audio_engine(registry, SHARED))
    client = RecordingClient()

    with caplog.at_level(logging.INFO, logger=hc.log.name):
        hc.Applier(client, root, env, dry_run=True).speech()

    assert env["HEARTH_ENGINE_KEY"] == FAKE_KEY
    assert ENGINE in caplog.text and '"OPENAI_API_KEY": "***"' in caplog.text
    assert FAKE_KEY not in caplog.text
    assert [method for method, _ in client.calls] == ["GET"]


def test_the_default_key_file_is_in_the_checkout_of_opentranscribe(tmp_path):
    secrets = tmp_path / "OpenTranscribe" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / "ot_engine_client_hearth").write_text(FAKE_KEY)

    assert hc.with_secret_files({})["HEARTH_ENGINE_KEY"] == FAKE_KEY


def test_configure_without_the_key_says_which_one_is_missing(registry, tmp_path):
    root = configure_root(tmp_path, apply_audio_engine(registry, SHARED))

    with pytest.raises(hc.ConfigureError, match="HEARTH_ENGINE_KEY"):
        hc.Applier(RecordingClient(), root, {}, dry_run=True).speech()


def test_the_overlay_joins_the_two_callers_to_the_external_network():
    text = OVERLAY.read_text(encoding="utf-8")
    body = yaml.safe_load(text)

    services = body["services"]
    assert sorted(services) == ["hearth-gateway", "open-webui"]
    for service in services.values():
        assert service["networks"] == ["oi_net", "engine_shared"]
    assert body["networks"]["engine_shared"]["external"] is True
    assert "ot-engine-shared" in body["networks"]["engine_shared"]["name"]
    assert services["hearth-gateway"]["secrets"] == ["hearth_engine_key"]
    # Open WebUI gets the key from the configure script, not from a mount or an environment variable.
    assert set(services["open-webui"]) == {"networks"}


def key_file(tmp_path: Path) -> Path:
    path = tmp_path / "engine_key"
    path.write_text(FAKE_KEY)
    return path


def engine_up(hearth, tmp_path, *extra, missing_network=False):
    """`hearth.sh up` with a docker that, when asked to, has no shared engine network."""
    docker = tmp_path / "bin" / "docker"
    if missing_network:
        docker.write_text(
            '#!/bin/sh\necho "$*" >> "$FAKE_DOCKER_LOG"\n'
            'case "$*" in "network inspect ot-engine-shared") exit 1 ;; esac\n'
        )
    return hearth("up", extra=extra)


def compose_calls(calls):
    return [c for c in calls if c.startswith("compose")]


def test_up_without_the_engine_works_where_its_network_does_not_exist(hearth, tmp_path):
    result, calls = engine_up(hearth, tmp_path, missing_network=True)

    assert result.returncode == 0, result.stderr
    assert compose_calls(calls)
    assert not [c for c in calls if "hearth-engine" in c or "ot-engine" in c]


def test_up_with_the_engine_adds_the_overlay(hearth, tmp_path):
    result, calls = engine_up(
        hearth,
        tmp_path,
        "HEARTH_AUDIO_ENGINE=shared",
        f"HEARTH_ENGINE_KEY_FILE={key_file(tmp_path)}",
    )

    assert result.returncode == 0, result.stderr
    assert "-f compose/hearth-engine.yaml" in compose_calls(calls)[-1]
    assert FAKE_KEY not in result.stdout + result.stderr + "\n".join(calls)


@pytest.mark.parametrize(
    ("key", "missing_network", "words"),
    [(True, True, "--with-engine-share"), (False, False, "HEARTH_ENGINE_KEY_FILE")],
)
def test_up_with_the_engine_stops_before_starting_anything_when_it_cannot_join(
    hearth, tmp_path, key, missing_network, words
):
    path = key_file(tmp_path) if key else tmp_path / "absent"
    result, calls = engine_up(
        hearth,
        tmp_path,
        "HEARTH_AUDIO_ENGINE=shared",
        f"HEARTH_ENGINE_KEY_FILE={path}",
        missing_network=missing_network,
    )

    assert result.returncode != 0 and words in result.stderr
    assert not compose_calls(calls)


def test_hearth_never_attaches_the_engine_network_by_hand():
    script = (ROOT / "scripts" / "hearth.sh").read_text(encoding="utf-8")
    connects = [x for x in script.splitlines() if "docker network connect" in x]

    assert not [x for x in connects if "engine" in x.lower()]
