"""Live checks of the running Hearth stack. Coordinator wave only (`pytest -m wave`); needs HEARTH_API_KEY and the stack up."""

from __future__ import annotations

import os

import httpx
import pytest

pytestmark = pytest.mark.wave

GATEWAY = os.environ.get("HEARTH_GATEWAY_URL", "http://127.0.0.1:8032")
HEADERS = {"Authorization": f"Bearer {os.environ.get('HEARTH_API_KEY', '')}"}


def test_gateway_is_healthy_and_requires_the_key():
    assert httpx.get(f"{GATEWAY}/health", timeout=5).status_code == 200
    assert httpx.get(f"{GATEWAY}/v1/models", timeout=5).status_code == 401


def test_status_feed_lists_every_registry_model_with_a_state():
    feed = httpx.get(f"{GATEWAY}/v1/hearth/status", headers=HEADERS, timeout=10).json()
    assert feed["models"]
    assert {m["state"] for m in feed["models"]} <= {
        "stopped",
        "loading",
        "ready",
        "unloading",
        "unavailable",
        "error",
    }


def test_video_models_are_listed_in_the_llama_swap_object_shape():
    data = httpx.get(f"{GATEWAY}/v1/models", headers=HEADERS, timeout=10).json()["data"]
    assert data and all(m["status"]["value"] in ("loaded", "unloaded") for m in data)
