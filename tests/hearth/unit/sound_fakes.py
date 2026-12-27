"""Fake OpenSoundRoom answers shared by the sound tests, in the shapes of its contract (/v1)."""

from __future__ import annotations

import httpx
import respx

SOUND = "http://opensoundroom-api:8000"
SPEAK = "http://open_speakers-backend:8080"
AUDIO = "http://openaudio-api:8080"
SWAP = "http://hearth-swap:8080"


def _model(model_id, state, gpu, limits, **more):
    return {
        "id": model_id,
        "name": model_id,
        "kind": "sound",
        "state": state,
        "gpu": gpu,
        "vram_mb": 16000,
        "busy": False,
        "available": True,
        "reason": None,
        "source": "opensoundroom",
        "licence": {"id": "MIT", "url": "u", "home_use_only": False},
        "home_use_only": False,
        "capabilities": ["music"],
        "limits": limits,
        **more,
    }


SOUND_FEED = {
    "updated_at": 1,
    "pools": [],
    "models": [
        _model(
            "ace-step-1.5-xl-turbo",
            "loading",
            2,
            {"min_seconds": 10.0, "max_seconds": 600.0},
        ),
        _model(
            "moss-soundeffect-v2",
            "stopped",
            None,
            {"min_seconds": 1.0, "max_seconds": 30.0},
        ),
    ],
}


def mock_stack(sound_feed=SOUND_FEED):
    """Everything the status feed reads, mocked; returns the routes that carry a service's token."""
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    for url in (
        "http://vllm-glimmer-gptq:8000/health",
        "http://docling:5001/health",
        f"{SPEAK}/health",
    ):
        respx.get(url).respond(200)
    calls = {
        "speech": respx.get(f"{SPEAK}/v1/status").respond(json={"models": []}),
        "audio": respx.get(f"{AUDIO}/v1/status").respond(json={"models": []}),
        "sound": respx.get(f"{SOUND}/v1/status"),
    }
    if sound_feed is None:
        calls["sound"].mock(side_effect=httpx.ConnectError("down"))
    else:
        calls["sound"].respond(json=sound_feed)
    return calls
