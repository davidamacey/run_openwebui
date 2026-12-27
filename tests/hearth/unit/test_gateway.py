from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import respx
from conftest import AUTH, REGISTRY
from fastapi.testclient import TestClient
from hearth_gateway.app import create_app
from hearth_gateway.jobs import JobService, QueueFull, video_params
from hearth_gateway.registry import load_registry
from hearth_gateway.settings import Settings
from hearth_gateway.status import map_state
from hearth_gateway.upstream import Upstream

SWAP = "http://hearth-swap:8080"
SPEC = {
    "fps": 24,
    "size_multiple": 32,
    "default_size": "960x544",
    "default_seconds": 5,
    "max_seconds": 10,
    "frame_rule": "8k+1",
}


@pytest.mark.parametrize(
    ("seconds", "size", "frames", "width", "height"),
    [
        (None, None, 121, 960, 544),
        (1, "1000x700", 25, 992, 672),
        (30, "64x64", 241, 64, 64),
        (2.5, "10x10", 65, 32, 32),
    ],
)
def test_video_params_round_frames_to_8k_plus_1_and_size_to_32(
    seconds, size, frames, width, height
):
    got = video_params(SPEC, seconds, size)
    assert (got["num_frames"], got["width"], got["height"]) == (frames, width, height)
    assert (got["num_frames"] - 1) % 8 == 0


@pytest.mark.parametrize(
    ("swap_state", "feed_state"),
    [
        (None, "stopped"),
        ("starting", "loading"),
        ("ready", "ready"),
        ("stopping", "unloading"),
        ("shutdown", "error"),
    ],
)
def test_every_llama_swap_state_maps_to_a_feed_state(swap_state, feed_state):
    assert map_state(swap_state) == feed_state


def _service(stack: Settings, **override):
    registry = load_registry(REGISTRY)
    avail = {
        r["id"]: r
        for r in json.loads((stack.generated_dir / "availability.json").read_text())
    }
    settings = Settings(**{**stack.__dict__, **override})
    up = Upstream(settings.swap_url, settings.api_key, 2.0, httpx.Timeout(5.0))
    return JobService(settings, registry, avail, up), up


def test_queue_full_raises_after_the_bound(stack):
    async def go():
        service, up = _service(stack)
        await service.start()
        try:
            for _ in range(4):
                service.submit("ltx-2.5-distilled", "a fox", None, None, None)
            with pytest.raises(QueueFull):
                service.submit("ltx-2.5-distilled", "a fox", None, None, None)
        finally:
            await service.stop()
            await up.aclose()

    with respx.mock:
        asyncio.run(go())


@respx.mock
def test_worker_writes_the_video_and_reports_completed(stack):
    respx.get(f"{SWAP}/running").respond(
        json={"running": [{"model": "ltx-2.5-distilled", "state": "ready"}]}
    )
    route = respx.post(f"{SWAP}/upstream/ltx-2.5-distilled/v1/videos/sync").respond(
        content=b"MP4DATA"
    )

    async def go():
        service, up = _service(stack)
        await service.start()
        record = service.submit(
            "ltx-2.5-distilled", "a fox", 2, "960x544", ("f.png", b"img", "image/png")
        )
        await service._queues["ltx-2.5-distilled"].join()
        await service.stop()
        await up.aclose()
        return record, service

    record, service = asyncio.run(go())
    assert record["status"] == "completed" and record["progress"] == 100
    assert service.content_path(record["id"]).read_bytes() == b"MP4DATA"
    body = route.calls.last.request.content
    assert (
        b'name="num_frames"' in body
        and b"49" in body
        and b'name="input_reference"' in body
    )
    assert service.busy_models() == set()


@respx.mock
def test_upstream_error_fails_the_job_with_a_message(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    respx.post(f"{SWAP}/upstream/ltx-2.5-distilled/v1/videos/sync").respond(
        status_code=500, text="boom"
    )

    async def go():
        service, up = _service(stack)
        await service.start()
        record = service.submit("ltx-2.5-distilled", "a fox", None, None, None)
        await service._queues["ltx-2.5-distilled"].join()
        await service.stop()
        await up.aclose()
        return record

    record = asyncio.run(go())
    assert record["status"] == "failed" and "500" in record["error"]["message"]


@respx.mock
def test_transport_error_fails_the_job(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    respx.post(f"{SWAP}/upstream/ltx-2.5-distilled/v1/videos/sync").mock(
        side_effect=httpx.ConnectError("down")
    )

    async def go():
        service, up = _service(stack)
        await service.start()
        record = service.submit("ltx-2.5-distilled", "a fox", None, None, None)
        await service._queues["ltx-2.5-distilled"].join()
        await service.stop()
        await up.aclose()
        return record

    assert asyncio.run(go())["status"] == "failed"


def test_unavailable_model_fails_at_once_with_the_registry_reason(stack, tmp_path):
    (stack.generated_dir / "availability.json").write_text(
        json.dumps(
            [
                {
                    "id": "ltx-2.5-distilled",
                    "available": False,
                    "reason": "video needs the second GPU",
                }
            ]
        )
    )

    async def go():
        service, up = _service(stack)
        await service.start()
        record = service.submit("ltx-2.5-distilled", "a fox", None, None, None)
        await service.stop()
        await up.aclose()
        return record

    record = asyncio.run(go())
    assert record["status"] == "failed" and record["error"] == {
        "message": "video needs the second GPU"
    }


def test_endpoints_require_the_api_key(stack):
    with TestClient(create_app(stack)) as client:
        assert client.get("/health").status_code == 200
        for method, path in [
            ("get", "/v1/models"),
            ("get", "/v1/hearth/status"),
            ("post", "/v1/videos"),
            ("get", "/v1/videos/x"),
            ("post", "/v1/hearth/models/flux-3-image-klein/load"),
        ]:
            assert getattr(client, method)(path).status_code == 401
            assert (
                getattr(client, method)(
                    path, headers={"Authorization": "Bearer wrong"}
                ).status_code
                == 401
            )


@respx.mock
def test_models_list_uses_the_llama_swap_object_shape(stack):
    respx.get(f"{SWAP}/running").respond(
        json={"running": [{"model": "ltx-2.5-distilled", "state": "ready"}]}
    )
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(stack)) as client:
        body = client.get("/v1/models", headers=AUTH).json()
    assert body == {
        "object": "list",
        "data": [
            {
                "id": "ltx-2.5-distilled",
                "object": "model",
                "name": "LTX-2.5 distilled",
                "status": {"value": "loaded"},
            }
        ],
    }


@respx.mock
def test_create_video_returns_a_queued_job_record(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    respx.post(f"{SWAP}/upstream/ltx-2.5-distilled/v1/videos/sync").respond(
        content=b"x"
    )
    with TestClient(create_app(stack)) as client:
        resp = client.post(
            "/v1/videos",
            headers=AUTH,
            data={
                "model": "ltx-2.5-distilled",
                "prompt": "a fox",
                "seconds": "5",
                "size": "960x544",
                "extra": "ignored",
            },
        )
        assert resp.status_code == 200
        job = resp.json()
        assert (
            job["object"] == "video"
            and job["model"] == "ltx-2.5-distilled"
            and job["progress"] == 0
        )
        assert (
            job["size"] == "960x544" and job["seconds"] == "5" and "created_at" in job
        )
        assert client.get(f"/v1/videos/{job['id']}", headers=AUTH).status_code == 200
        assert client.get("/v1/videos/nope", headers=AUTH).status_code == 404
        assert (
            client.post(
                "/v1/videos", headers=AUTH, data={"model": "none", "prompt": "x"}
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/v1/videos",
                headers=AUTH,
                data={"model": "ltx-2.5-distilled", "prompt": "x", "size": "big"},
            ).status_code
            == 422
        )


def test_queue_full_answers_429_with_retry_after(stack):
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(3600)
        raise AssertionError("unreachable")

    with respx.mock, TestClient(create_app(stack)) as client:
        respx.get(f"{SWAP}/running").respond(json={"running": []})
        respx.post(f"{SWAP}/upstream/ltx-2.5-distilled/v1/videos/sync").mock(
            side_effect=hang
        )
        answers = [
            client.post(
                "/v1/videos",
                headers=AUTH,
                data={"model": "ltx-2.5-distilled", "prompt": "x"},
            )
            for _ in range(8)
        ]
    codes = [r.status_code for r in answers]
    assert codes.count(200) <= 5 and 429 in codes
    refused = next(r for r in answers if r.status_code == 429)
    assert refused.headers["Retry-After"] == "60"


STATIC = {
    "glimmer": "http://vllm-glimmer-gptq:8000/health",
    "docling": "http://docling:5001/health",
}
SPEAK = "http://open_speakers-backend:8080"
AUDIO = "http://openaudio-api:8080"
AUDIO_FEED = {
    "updated_at": 1,
    "pools": [],
    "models": [
        {
            "id": "Ceva-IP/DPDFNet:dpdfnet2_48khz_hr",
            "name": "DPDFNet:dpdfnet2_48khz_hr",
            "kind": "audio-processing",
            "state": "ready",
            "gpu": None,
            "vram_mb": 0,
            "expected_load_s": 0.5,
            "busy": False,
            "available": True,
            "reason": None,
            "source": "openaudio",
            "capabilities": ["denoise", "speech-enhancement"],
            "best_for": "Washing background noise out of speech.",
        },
        {
            "id": "facebook/sam-audio-small",
            "name": "sam-audio-small",
            "kind": "audio-processing",
            "state": "stopped",
            "gpu": 0,
            "vram_mb": 3584,
            "expected_load_s": 40.0,
            "busy": True,
            "available": True,
            "reason": None,
            "source": "openaudio",
            "capabilities": ["separation"],
            "best_for": "Pulling one sound out of a mix.",
        },
    ],
}


def _mock_static(docling: int = 200, audio_feed=AUDIO_FEED, speech_health: int = 200):
    respx.get(f"{SPEAK}/health").respond(speech_health)
    respx.get(STATIC["glimmer"]).respond(200)
    respx.get(STATIC["docling"]).respond(docling)
    if audio_feed is None:
        respx.get(f"{AUDIO}/v1/status").mock(side_effect=httpx.ConnectError("down"))
    else:
        respx.get(f"{AUDIO}/v1/status").respond(json=audio_feed)
    respx.get("http://opensoundroom-api:8000/v1/status").respond(json={"models": []})


@respx.mock
def test_status_feed_covers_states_pools_and_speech(stack):
    respx.get(f"{SWAP}/running").respond(
        json={"running": [{"model": "flux-3-image-klein", "state": "starting"}]}
    )
    _mock_static(503)
    respx.get(f"{SPEAK}/v1/status").respond(
        json={
            "models": [
                {
                    "id": "kokoro",
                    "state": "loaded",
                    "vram_used_gb": 0.5,
                    "last_used_at": None,
                },
                {"id": "f5-tts", "state": "idle"},
                {"id": "brand-new", "state": "loading"},
            ]
        }
    )
    with TestClient(create_app(stack)) as client:
        feed = client.get("/v1/hearth/status", headers=AUTH).json()
    models = {m["id"]: m for m in feed["models"]}
    assert feed["profile"] == "home"
    assert (
        models["flux-3-image-klein"]["state"] == "loading"
        and models["flux-3-image-klein"]["gpu"] == 2
    )
    assert models["flux-2-klein-4b"]["state"] == "stopped"
    assert (
        models["muse-glimmer-gptq"]["state"] == "ready"
        and models["docling"]["state"] == "error"
    )
    assert (
        models["kokoro"]["state"] == "ready"
        and models["kokoro"]["vram_mb"] == 512
        and models["kokoro"]["gpu"] == 1
    )
    assert models["f5-tts"]["state"] == "stopped"
    assert models["qwen3-tts"]["state"] == "unavailable"
    assert (
        models["brand-new"]["available"] is False
        and models["brand-new"]["capabilities"] == []
    )
    assert {"name": "gpu2", "gpu": 2, "limit_mb": 40960, "used_mb": 22528} in feed[
        "pools"
    ]
    assert {"name": "gpu1", "gpu": 1, "limit_mb": 11264, "used_mb": 0} in feed["pools"]
    required = {
        "id",
        "name",
        "kind",
        "state",
        "gpu",
        "vram_mb",
        "expected_load_s",
        "since",
        "busy",
        "available",
        "reason",
        "source",
        "capabilities",
        "summary",
        "best_for",
        "vram_gb",
        "licence",
        "home_use_only",
        "voices_endpoint",
    }
    assert all(required <= set(m) for m in feed["models"])


@respx.mock
def test_feed_carries_capabilities_best_for_and_voices_endpoint(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(stack)) as client:
        models = {
            m["id"]: m
            for m in client.get("/v1/hearth/status", headers=AUTH).json()["models"]
        }
    assert models["flux-3-image-klein"]["capabilities"] == [
        "text-in-image",
        "editing",
        "multi-reference",
    ]
    assert (
        models["flux-3-image-klein"]["home_use_only"] is True
        and models["flux-3-image-klein"]["vram_gb"] == 19
    )
    assert models["flux-2-klein-4b"]["home_use_only"] is False
    assert models["f5-tts"]["capabilities"] == ["voice-cloning", "multilingual"]
    assert models["f5-tts"]["voices_endpoint"] == "/v1/hearth/models/f5-tts/voices"
    assert models["flux-3-image-klein"]["voices_endpoint"] is None


@respx.mock
def test_voices_pass_through_the_live_list_including_cloned_voices(stack):
    live = {
        "voices": [
            {"id": "alloy", "name": "alloy"},
            {"id": "11", "name": "Grandma (cloned)"},
        ]
    }
    respx.get(f"{SPEAK}/v1/audio/voices").respond(json=live)
    with TestClient(create_app(stack)) as client:
        assert (
            client.get("/v1/hearth/models/f5-tts/voices", headers=AUTH).json() == live
        )
        assert (
            client.get(
                "/v1/hearth/models/flux-3-image-klein/voices", headers=AUTH
            ).status_code
            == 404
        )
        assert (
            client.get("/v1/hearth/models/nope/voices", headers=AUTH).status_code == 404
        )
        assert client.get("/v1/hearth/models/f5-tts/voices").status_code == 401


@respx.mock
def test_voices_error_is_a_502(stack):
    respx.get(f"{SPEAK}/v1/audio/voices").mock(side_effect=httpx.ConnectError("down"))
    with TestClient(create_app(stack)) as client:
        assert (
            client.get("/v1/hearth/models/kokoro/voices", headers=AUTH).status_code
            == 502
        )


@respx.mock
def test_unreachable_speech_feed_is_reported_as_error(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").mock(side_effect=httpx.ConnectError("down"))
    with TestClient(create_app(stack)) as client:
        models = {
            m["id"]: m
            for m in client.get("/v1/hearth/status", headers=AUTH).json()["models"]
        }
    assert models["kokoro"]["state"] == "error"


@respx.mock
def test_swap_down_marks_started_models_as_error(stack):
    respx.get(f"{SWAP}/running").mock(side_effect=httpx.ConnectError("down"))
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(stack)) as client:
        models = {
            m["id"]: m
            for m in client.get("/v1/hearth/status", headers=AUTH).json()["models"]
        }
    assert models["flux-3-image-klein"]["state"] == "error"


@respx.mock
def test_load_answers_202_and_unload_calls_llama_swap(stack):
    respx.get(f"{SWAP}/upstream/flux-3-image-klein/health").respond(200)
    unload = respx.post(f"{SWAP}/api/models/unload/flux-3-image-klein").respond(200)
    with TestClient(create_app(stack)) as client:
        assert (
            client.post(
                "/v1/hearth/models/flux-3-image-klein/load", headers=AUTH
            ).status_code
            == 202
        )
        assert (
            client.post(
                "/v1/hearth/models/flux-3-image-klein/unload", headers=AUTH
            ).status_code
            == 200
        )
        assert (
            client.post("/v1/hearth/models/nope/load", headers=AUTH).status_code == 404
        )
        assert (
            client.post("/v1/hearth/models/docling/unload", headers=AUTH).status_code
            == 409
        )
    assert unload.called


@respx.mock
def test_unload_is_refused_while_a_video_runs_on_the_model(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(stack)) as client:
        client.app.state.jobs._running.add("ltx-2.5-distilled")
        resp = client.post("/v1/hearth/models/ltx-2.5-distilled/unload", headers=AUTH)
        assert resp.status_code == 409
        feed = client.get("/v1/hearth/status", headers=AUTH).json()
    assert {m["id"]: m for m in feed["models"]}["ltx-2.5-distilled"]["busy"] is True


def test_settings_require_an_api_key():
    with pytest.raises(RuntimeError, match="HEARTH_API_KEY"):
        Settings.from_env({})


@respx.mock
def test_service_token_is_sent_to_the_speech_service_only(stack):
    from dataclasses import replace

    live = respx.get(f"{SPEAK}/v1/audio/voices").respond(json={"voices": []})
    swap = respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(replace(stack, service_token="speak-token"))) as client:
        client.get("/v1/hearth/models/kokoro/voices", headers=AUTH)
        client.get("/v1/hearth/status", headers=AUTH)
    assert live.calls.last.request.headers["authorization"] == "Bearer speak-token"
    assert (
        swap.calls.last.request.headers["authorization"]
        == f"Bearer {AUTH['Authorization'].split()[1]}"
    )


@respx.mock
def test_openaudio_is_listed_as_a_service_and_its_models_come_from_its_feed(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(stack)) as client:
        models = {
            m["id"]: m
            for m in client.get("/v1/hearth/status", headers=AUTH).json()["models"]
        }
    service = models["openaudio"]
    assert service["kind"] == "audio-processing" and service["state"] == "ready"
    assert service["gpu"] is None and service["vram_mb"] == 0
    assert service["busy"] is True and service["available"] is True
    assert "denoise" in service["capabilities"]
    noise = models["Ceva-IP/DPDFNet:dpdfnet2_48khz_hr"]
    assert noise["kind"] == "audio-processing" and noise["state"] == "ready"
    assert noise["capabilities"] == ["denoise", "speech-enhancement"]
    assert models["facebook/sam-audio-small"]["state"] == "stopped"


@respx.mock
def test_openaudio_down_is_an_error_entry(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static(audio_feed=None)
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": []})
    with TestClient(create_app(stack)) as client:
        models = {
            m["id"]: m
            for m in client.get("/v1/hearth/status", headers=AUTH).json()["models"]
        }
    assert models["openaudio"]["state"] == "error"


def _speech_item(model_id, state):
    """One model as OpenSpeakers' /v1/status reports it: always available, on its own GPU 0."""
    return {
        "id": model_id,
        "name": model_id,
        "kind": "speech",
        "state": state,
        "gpu": 0,
        "vram_mb": 12288,
        "expected_load_s": None,
        "busy": False,
        "available": True,
        "reason": None,
        "source": "openspeakers",
    }


# The running service lists only its voice models; speech to text is not in this feed.
SPEECH_FEED = {
    "models": [
        _speech_item("kokoro", "ready"),
        _speech_item("vibevoice-1.5b", "stopped"),
        _speech_item("chatterbox", "ready"),
    ]
}


def _feed_models(stack):
    with TestClient(create_app(stack)) as client:
        body = client.get("/v1/hearth/status", headers=AUTH).json()
    return {m["id"]: m for m in body["models"]}


@respx.mock
def test_speech_models_without_a_placement_are_not_available(stack):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json=SPEECH_FEED)
    models = _feed_models(stack)
    for model_id in ("vibevoice-1.5b", "chatterbox"):
        entry = models[model_id]
        assert entry["available"] is False and entry["state"] == "unavailable"
        assert entry["reason"] == "not set up in Hearth's home profile"
        assert entry["gpu"] is None and entry["vram_mb"] is None
    assert models["kokoro"]["available"] is True
    assert models["facebook/sam-audio-small"]["available"] is True


@pytest.mark.parametrize(
    ("health", "state", "available", "reason"),
    [(200, "ready", True, None), (503, "error", True, "health check failed")],
)
@respx.mock
def test_speech_to_text_is_judged_by_the_service_health(
    stack, health, state, available, reason
):
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static(speech_health=health)
    respx.get(f"{SPEAK}/v1/status").respond(json=SPEECH_FEED)
    entry = _feed_models(stack)["whisper-1"]
    assert entry["kind"] == "transcription" and entry["source"] == "static"
    assert (entry["state"], entry["available"], entry["reason"]) == (
        state,
        available,
        reason,
    )


@respx.mock
def test_a_model_its_own_service_calls_unavailable_is_not_offered(stack):
    off = _speech_item("facebook/sam-audio-base", "stopped")
    off["kind"] = "audio-processing"
    off["available"] = False
    off["reason"] = "switched off in that service"
    respx.get(f"{SWAP}/running").respond(json={"running": []})
    _mock_static()
    respx.get(f"{SPEAK}/v1/status").respond(json={"models": [off]})

    entry = _feed_models(stack)["facebook/sam-audio-base"]

    assert entry["available"] is False
    assert entry["reason"] == "switched off in that service"
