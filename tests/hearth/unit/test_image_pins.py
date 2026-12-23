"""Every image a compose file pulls is pinned by digest, except those listed here. The list only shrinks."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
# Built on the machine itself (no registry digest to pin), or a model server still pinned by tag only.
UNPINNED = {
    "${HEARTH_WEBUI_IMAGE:-hearth-webui:v0.14.3-hearth.1}",
    "${VLLM_GEMMA4_12B_QAT_IMAGE:-vllm/vllm-openai:muse-glimmer-15-x86_64-cu130}",
    "${VLLM_GEMMA4_31B_QAT_IMAGE:-vllm/vllm-openai:muse-glimmer-15-x86_64-cu130}",
    "${VLLM_QWEN38_FP8_IMAGE:-vllm/vllm-openai:muse-glimmer-15-x86_64-cu130}",
    "${VLLM_QWEN38_INT4_IMAGE:-vllm/vllm-openai:muse-glimmer-15-x86_64-cu130}",
    "${VLLM_QWEN4_IMAGE:-vllm/vllm-openai:qwen4}",
    "ghcr.io/ggml-org/llama.cpp:server-cuda",
    "hearth-build:0.1.0",
    "hearth-gateway:0.1.0",
    "hearth-swap:v285.1",
    "ollama/ollama:${OLLAMA_DOCKER_TAG-latest}",
    "vllm/vllm-openai:gemma4-cu130",
    "vllm/vllm-openai:inkling-2-mini",
    "vllm/vllm-openai:muse-glimmer-15-x86_64-cu130",
}


class ComposeLoader(yaml.SafeLoader):
    """Reads compose's merge tags (`!override`, `!reset`); no image hides under one."""


ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def compose_files() -> list[Path]:
    found = [ROOT / "docker-compose.yaml", ROOT / "edge/compose.yaml"]
    return [*found, ROOT / "gate/compose.yaml", *sorted(ROOT.glob("compose/*.yaml"))]


def test_every_pulled_image_is_pinned_by_digest():
    services = [
        service
        for path in compose_files()
        for service in (
            yaml.load(path.read_text(), ComposeLoader).get("services") or {}
        ).values()
    ]
    unpinned = {
        s["image"] for s in services if "@sha256:" not in s.get("image", "@sha256:")
    }
    assert unpinned - UNPINNED == set(), "pin it as tag@sha256:<index digest>"
    assert UNPINNED - unpinned == set(), "now pinned or gone: remove it from the list"
