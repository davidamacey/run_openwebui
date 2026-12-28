"""The sound models (OpenSoundRoom) in the registry and in the status feed."""

from __future__ import annotations

import httpx
import pytest
import respx
from conftest import AUTH
from fastapi.testclient import TestClient
from hearth_gateway.app import create_app
from hearth_gateway.registry import RegistryError, availability, validate
from sound_fakes import SOUND, SOUND_FEED, mock_stack

MUSIC = "ace-step-1.5-xl-turbo"
EFFECTS = "moss-soundeffect-v2"


@pytest.mark.parametrize(
    ("model_id", "capability", "default"),
    [(MUSIC, "music", "music"), (EFFECTS, "sound-effects", "sound_effect")],
)
def test_each_sound_model_is_a_static_entry_with_no_gpu_of_ours(
    registry, model_id, capability, default
):
    entry = registry["models"][model_id]
    assert entry["kind"] == "sound" and entry["route"] == "static"
    assert capability in entry["capabilities"]
    assert registry["defaults"][default] == model_id
    assert entry["status_url"] == f"{SOUND}/v1/status"
    assert entry["token_env"] == "OPENSOUNDROOM_API_TOKEN"
    assert all(p == {"gpu": None, "vram_mb": 0} for p in entry["placement"].values())
    for profile in registry["profiles"]:
        assert {a.id: a for a in availability(registry, profile, {})}[
            model_id
        ].available


def test_a_sound_model_needs_a_licence(registry):
    del registry["models"][MUSIC]["licence"]
    with pytest.raises(RegistryError, match="licence"):
        validate(registry)


def test_a_sound_model_needs_a_status_url(registry):
    del registry["models"][MUSIC]["status_url"]
    with pytest.raises(RegistryError, match="status_url"):
        validate(registry)


def test_a_sound_model_rejects_a_word_of_another_kind(registry):
    registry["models"][MUSIC]["capabilities"] = ["voice-cloning"]
    with pytest.raises(RegistryError, match="voice-cloning"):
        validate(registry)


def test_the_default_music_model_must_make_music(registry):
    registry["defaults"]["music"] = EFFECTS
    with pytest.raises(RegistryError, match="defaults.music"):
        validate(registry)


def test_a_token_name_outside_the_list_is_refused(registry):
    """A registry edit must not be able to send one of Hearth's own keys to a service."""
    registry["models"][MUSIC]["token_env"] = "HEARTH_API_KEY"
    with pytest.raises(RegistryError, match="token_env"):
        validate(registry)


def feed_models(stack):
    with TestClient(create_app(stack)) as client:
        body = client.get("/v1/hearth/status", headers=AUTH).json()
    return {m["id"]: m for m in body["models"]}


@respx.mock
def test_the_feed_keeps_a_sound_models_limits_and_card(stack):
    mock_stack(sound_feed=SOUND_FEED)
    models = feed_models(stack)
    music = models[MUSIC]
    assert music["kind"] == "sound" and music["state"] == "loading"
    assert music["available"] is True and music["gpu"] == 2
    assert music["limits"]["max_seconds"] == 600.0
    assert music["licence"] == "MIT"
    assert models[EFFECTS]["state"] == "stopped"
    assert models[EFFECTS]["limits"]["max_seconds"] == 30.0


@respx.mock
def test_a_sound_app_that_is_off_is_an_error_and_the_rest_still_lists(stack):
    mock_stack(sound_feed=None)
    models = feed_models(stack)
    assert models[MUSIC]["state"] == "error"
    assert models[MUSIC]["reason"] == "its status feed is not reachable"
    assert models["flux-3-image-klein"]["state"] == "stopped"


@respx.mock
def test_a_model_only_the_sound_app_lists_has_its_licence_as_words(stack):
    extra = {
        **SOUND_FEED["models"][0],
        "id": "stable-audio-3-medium",
        "licence": {"id": "Stability-Community", "url": "u", "home_use_only": True},
    }
    mock_stack(sound_feed={"models": [*SOUND_FEED["models"], extra]})
    assert (
        feed_models(stack)["stable-audio-3-medium"]["licence"] == "Stability-Community"
    )


@respx.mock
def test_each_service_gets_its_own_token_and_no_other(stack):
    from dataclasses import replace

    calls = mock_stack(sound_feed=SOUND_FEED)
    settings = replace(stack, service_token="speak-token", sound_token="sound-token")
    with TestClient(create_app(settings)) as client:
        client.get("/v1/hearth/status", headers=AUTH)

    def sent(route):
        return route.calls.last.request.headers.get("authorization")

    assert sent(calls["speech"]) == "Bearer speak-token"
    assert sent(calls["sound"]) == "Bearer sound-token"
    assert sent(calls["audio"]) is None


def test_settings_read_the_sound_token_from_the_environment():
    from hearth_gateway.settings import Settings

    env = {"HEARTH_API_KEY": "k", "OPENSOUNDROOM_API_TOKEN": "s"}
    assert Settings.from_env(env).sound_token == "s"
    assert httpx  # respx patches httpx


@respx.mock
def test_the_feed_keeps_the_licence_as_words_and_in_full_beside_it(stack):
    mock_stack(sound_feed=SOUND_FEED)
    music = feed_models(stack)[MUSIC]
    assert music["licence"] == "MIT"
    assert music["licence_info"] == {"id": "MIT", "url": "u", "home_use_only": False}


@respx.mock
def test_a_sound_model_the_app_calls_unavailable_is_not_available(stack):
    off = {
        **SOUND_FEED["models"][1],
        "available": False,
        "reason": "its weights are not downloaded",
    }
    mock_stack(sound_feed={"models": [SOUND_FEED["models"][0], off]})
    effects = feed_models(stack)[EFFECTS]
    assert effects["available"] is False
    assert effects["state"] == "stopped"
    assert effects["reason"] == "its weights are not downloaded"
