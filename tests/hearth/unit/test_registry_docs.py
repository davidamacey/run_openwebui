"""The hand-written docs agree with hearth/registry.yaml, which is the source."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HEADER = ["Profile", "Chat", "Images and video", "Speech and transcription"]


def profile_table() -> list[list[str]]:
    """The rows of the table under "Profiles and memory" in docs/HEARTH_SERVING.md."""
    text = (ROOT / "docs" / "HEARTH_SERVING.md").read_text(encoding="utf-8")
    section = text.split("\n## Profiles and memory\n", 1)[1].split("\n## ", 1)[0]
    rows = [x for x in section.splitlines() if x.startswith("|")]
    return [[cell.strip() for cell in x.strip("|").split("|")] for x in rows]


def chat_cell(profile: dict) -> str:
    glimmer = profile["glimmer"]
    drafter = " with drafter" if "glimmer-gptq-draft" in glimmer["layers"] else ""
    return (
        f"Glimmer{drafter} on GPU {glimmer['gpu']} "
        f"(`gpu_util` {glimmer['gpu_util']}, {glimmer['max_len']} context)"
    )


def placed(registry: dict, name: str, kinds: set[str]) -> dict[str, dict]:
    return {
        model_id: model["placement"][name]
        for model_id, model in registry["models"].items()
        if model["kind"] in kinds and name in model["placement"]
    }


def media_cell(registry: dict, name: str) -> str:
    pools = {p["pool"] for p in placed(registry, name, {"image", "video"}).values()}
    limits = registry["profiles"][name]["pools"]
    return ", ".join(f"pool `{p}` of {limits[p]} MiB" for p in sorted(pools))


def speech_cell(registry: dict, name: str) -> str:
    where: dict[str, list[str]] = {}
    for model_id, place in placed(registry, name, {"speech", "transcription"}).items():
        # 1 MiB is the registry's smallest placement and stands for a model on the CPU.
        device = "the CPU" if place["vram_mb"] <= 1 else f"GPU {place['gpu']}"
        where.setdefault(device, []).append(f"`{model_id}`")
    cells = [f"{', '.join(ids)} on {device}" for device, ids in where.items()]
    return "; ".join(cells) or "not placed"


def test_the_table_has_one_row_per_registry_profile(registry):
    header, _rule, *rows = profile_table()

    assert header == HEADER
    assert [row[0] for row in rows] == [f"`{name}`" for name in registry["profiles"]]


@pytest.mark.parametrize("name", ["one-card", "two-card", "home"])
def test_a_profile_row_matches_the_registry(registry, name):
    (row,) = [r for r in profile_table() if r[0] == f"`{name}`"]

    assert row[1:] == [
        chat_cell(registry["profiles"][name]),
        media_cell(registry, name),
        speech_cell(registry, name),
    ]


def test_hearth_md_pulls_the_engine_image_the_registry_names(registry):
    engine = registry["engines"]["vllm-omni"]
    command = f"docker pull {engine['image']}@{engine['digest']}"

    assert command in (ROOT / "docs" / "HEARTH.md").read_text(encoding="utf-8")
