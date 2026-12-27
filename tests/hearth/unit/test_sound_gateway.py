"""The /v1/sound pass-through to OpenSoundRoom: what it forwards, what it rewrites and what it refuses."""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
import respx
from conftest import AUTH
from fastapi.testclient import TestClient
from hearth_gateway.app import create_app
from sound_fakes import SOUND, SWAP

JOB = "11111111-1111-7111-8111-111111111111"
OUT = "22222222-2222-4222-8222-222222222222"
TOKEN = "sound-token"


@pytest.fixture
def client(stack):
    with TestClient(create_app(replace(stack, sound_token=TOKEN))) as test_client:
        yield test_client


def job(status="succeeded", outputs=None):
    return {
        "job_id": JOB,
        "operation": "music",
        "status": status,
        "progress": 1.0,
        "summary": "s",
        "outputs": outputs or [],
        "error": None,
    }


OUTPUT = {"id": OUT, "url": f"/v1/outputs/{OUT}", "media_type": "audio/flac"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/v1/sound/operations"),
        ("post", "/v1/sound/jobs"),
        ("get", f"/v1/sound/jobs/{JOB}"),
        ("post", f"/v1/sound/jobs/{JOB}/cancel"),
        ("get", "/v1/sound/library/search?q=rain"),
        ("get", f"/v1/sound/outputs/{OUT}"),
    ],
)
def test_every_route_needs_the_hearth_key(client, method, path):
    assert getattr(client, method)(path).status_code == 401


@respx.mock
def test_a_job_is_forwarded_with_the_sound_token_and_its_paths_point_at_hearth(client):
    route = respx.post(f"{SOUND}/v1/jobs").respond(
        202, json={"job_id": JOB, "status": "queued", "poll": f"/v1/jobs/{JOB}"}
    )
    body = {"operation": "music", "params": {"prompt": "a fox", "seconds": 20}}
    answer = client.post(
        "/v1/sound/jobs", json=body, headers={**AUTH, "Idempotency-Key": "abc"}
    )
    sent = route.calls.last.request
    assert answer.status_code == 202
    assert answer.json()["poll"] == f"/v1/sound/jobs/{JOB}"
    assert json.loads(sent.content) == body
    assert sent.headers["authorization"] == f"Bearer {TOKEN}"
    assert sent.headers["idempotency-key"] == "abc"


@respx.mock
def test_a_jobs_output_address_points_at_hearth(client):
    respx.get(f"{SOUND}/v1/jobs/{JOB}").respond(json=job(outputs=[OUTPUT]))
    got = client.get(f"/v1/sound/jobs/{JOB}", headers=AUTH).json()
    assert got["outputs"][0]["url"] == f"/v1/sound/outputs/{OUT}"


@respx.mock
def test_a_refusal_passes_through_with_its_field_and_retry_after(client):
    refusal = {"code": "bad_params", "message": "too long", "field": "seconds"}
    respx.post(f"{SOUND}/v1/jobs").respond(422, json=refusal)
    answer = client.post("/v1/sound/jobs", json={}, headers=AUTH)
    assert answer.status_code == 422 and answer.json() == refusal
    respx.post(f"{SOUND}/v1/jobs").respond(
        429,
        json={"code": "queue_full", "message": "full"},
        headers={"Retry-After": "9"},
    )
    full = client.post("/v1/sound/jobs", json={}, headers=AUTH)
    assert full.status_code == 429 and full.headers["Retry-After"] == "9"


@respx.mock
def test_a_cancel_and_the_operations_and_a_search_are_forwarded(client):
    cancel = respx.post(f"{SOUND}/v1/jobs/{JOB}/cancel").respond(json=job("cancelled"))
    respx.get(f"{SOUND}/v1/operations").respond(json={"operations": []})
    search = respx.get(f"{SOUND}/v1/library/search").respond(json={"items": []})
    assert client.post(f"/v1/sound/jobs/{JOB}/cancel", headers=AUTH).status_code == 200
    assert cancel.called
    assert client.get("/v1/sound/operations", headers=AUTH).json() == {"operations": []}
    client.get("/v1/sound/library/search?q=rain&kind=music&admin=1", headers=AUTH)
    assert dict(search.calls.last.request.url.params) == {"q": "rain", "kind": "music"}


@respx.mock
def test_a_stopped_sound_app_is_a_502_with_a_sentence(client):
    respx.get(f"{SOUND}/v1/operations").mock(side_effect=httpx.ConnectError("down"))
    answer = client.get("/v1/sound/operations", headers=AUTH)
    assert answer.status_code == 502
    assert answer.json()["code"] == "source_unavailable"
    assert "not answering" in answer.json()["message"]


@respx.mock
def test_a_refused_token_is_not_reported_as_the_callers_own_key(client):
    respx.get(f"{SOUND}/v1/operations").respond(401, json={"code": "token_required"})
    answer = client.get("/v1/sound/operations", headers=AUTH)
    assert answer.status_code == 502
    assert "OPENSOUNDROOM_API_TOKEN" in answer.json()["message"]


@respx.mock
def test_a_file_is_streamed_with_its_range(client):
    route = respx.get(f"{SOUND}/v1/outputs/{OUT}").respond(
        206,
        content=b"RIFFabc",
        headers={
            "Content-Type": "audio/flac",
            "Content-Range": "bytes 0-6/100",
            "Accept-Ranges": "bytes",
        },
    )
    answer = client.get(
        f"/v1/sound/outputs/{OUT}", headers={**AUTH, "Range": "bytes=0-6"}
    )
    assert answer.status_code == 206 and answer.content == b"RIFFabc"
    assert answer.headers["content-type"] == "audio/flac"
    assert answer.headers["content-range"] == "bytes 0-6/100"
    assert route.calls.last.request.headers["range"] == "bytes=0-6"


@respx.mock
def test_a_file_over_the_limit_is_refused(client, monkeypatch):
    from hearth_gateway import sound

    monkeypatch.setattr(sound, "MAX_OUTPUT_BYTES", 4)
    respx.get(f"{SOUND}/v1/outputs/{OUT}").respond(
        content=b"RIFFabc", headers={"Content-Type": "audio/flac"}
    )
    answer = client.get(f"/v1/sound/outputs/{OUT}", headers=AUTH)
    assert answer.status_code == 502 and "large" in answer.json()["message"]


@respx.mock
def test_a_file_that_grows_past_the_limit_is_cut_off(client, monkeypatch):
    from hearth_gateway import sound

    monkeypatch.setattr(sound, "MAX_OUTPUT_BYTES", 4)
    respx.get(f"{SOUND}/v1/outputs/{OUT}").mock(
        return_value=httpx.Response(200, stream=httpx.ByteStream(b"RIFFabc"))
    )
    with pytest.raises(sound.OutputTooLarge):
        client.get(f"/v1/sound/outputs/{OUT}", headers=AUTH)


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("get", "/v1/sound/api/models", 404),
        ("get", "/v1/sound/api/settings", 404),
        ("delete", f"/v1/sound/jobs/{JOB}", 405),
        ("get", "/v1/sound/jobs/..%2F..%2Fapi%2Fmodels", 404),
        ("get", "/v1/sound/jobs/not-a-uuid", 422),
        ("get", "/v1/sound/outputs/not-a-uuid", 422),
    ],
)
def test_only_the_named_paths_exist(client, method, path, status):
    assert getattr(client, method)(path, headers=AUTH).status_code == status


def test_a_job_body_over_the_limit_is_refused(client):
    answer = client.post("/v1/sound/jobs", content=b"x" * 70_000, headers=AUTH)
    assert answer.status_code == 413


@respx.mock
def test_without_a_sound_model_the_routes_say_so(stack):
    app = create_app(stack)
    with TestClient(app) as test_client:
        app.state.sound.base_url = None
        answer = test_client.get("/v1/sound/operations", headers=AUTH)
    assert answer.status_code == 503 and answer.json()["code"] == "not_ready"
    assert SWAP
