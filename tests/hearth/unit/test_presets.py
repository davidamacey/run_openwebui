"""Static checks on the Hearth model presets and the tool files they reference."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODELS = sorted((ROOT / "hearth/webui/models").glob("*.json"))
PRESETS = [p for p in MODELS if json.loads(p.read_text()).get("base_model_id")]
TOOLS = ROOT / "hearth/webui/tools"


def load(path):
    return json.loads(path.read_text())


def test_presets_exist():
    assert {p.stem for p in MODELS} >= {"hearth", "hearth-code"}


def test_ids_unique_and_match_file_names():
    ids = [load(p)["id"] for p in MODELS]
    assert len(ids) == len(set(ids))
    assert ids == [p.stem for p in MODELS]


@pytest.mark.parametrize("path", MODELS, ids=lambda p: p.stem)
def test_tool_ids_exist_as_files(path):
    for tool_id in load(path)["meta"].get("toolIds", []):
        assert (TOOLS / f"{tool_id}.py").is_file()
        assert (TOOLS / f"{tool_id}.valves.json").is_file()


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_default_features_are_enabled_capabilities(path):
    meta = load(path)["meta"]
    enabled = {k for k, v in meta["capabilities"].items() if v}
    assert set(meta.get("defaultFeatureIds", [])) <= enabled


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_system_prompt_under_250_words(path):
    assert len(load(path)["params"]["system"].split()) < 250


def test_hearth_prompt_names_both_generation_tools_and_limits():
    preset = load(ROOT / "hearth/webui/models/hearth.json")
    system = preset["params"]["system"]
    assert (
        "generate_image" in system
        and "generate_video" in system
        and "generate_speech" in system
    )
    assert "1344x768" in system and "768x1344" in system and "960x544" in system
    assert preset["meta"]["defaultFeatureIds"] == [
        "image_generation",
        "video_generation",
    ]
    assert preset["meta"]["toolIds"] == [
        "hearth_switchboard",
        "hearth_conversation",
        "hearth_recordings",
    ]
    assert preset["params"]["function_calling"] == "native"
    assert preset["base_model_id"] == "muse-glimmer-gptq"
    assert len(preset["meta"]["suggestion_prompts"]) == 4


def test_hearth_is_public_read():
    grants = load(ROOT / "hearth/webui/models/hearth.json")["access_grants"]
    assert {
        "principal_type": "user",
        "principal_id": "*",
        "permission": "read",
    } in grants


def test_code_preset_has_no_creative_defaults_and_high_effort():
    preset = load(ROOT / "hearth/webui/models/hearth-code.json")
    assert not preset["meta"].get("defaultFeatureIds")
    assert preset["params"]["reasoning_effort"] == "xhigh"
    assert preset["base_model_id"] == "muse-glimmer-gptq"
    assert "generate_image" not in preset["params"]["system"]


def test_no_lan_ip_or_secret_in_presets():
    for path in [*MODELS, *TOOLS.glob("*.valves.json")]:
        text = path.read_text()
        assert "192.168." not in text
        assert "sk-" not in text


def test_hearth_prompt_covers_model_advice_voices_and_consent():
    system = load(ROOT / "hearth/webui/models/hearth.json")["params"]["system"]
    for word in (
        "list_models",
        "list_voices",
        "clone_voice",
        "best_for",
        "own voice",
        "transcription",
    ):
        assert word in system


def test_every_base_model_is_registered_and_public_read():
    """Open WebUI refuses a preset for a non-admin unless its base model has its own public-read row."""
    by_id = {load(p)["id"]: load(p) for p in MODELS}
    for preset in by_id.values():
        base = preset.get("base_model_id")
        if not base:
            continue
        assert base in by_id, (
            f"{preset['id']}: base model {base} has no file in hearth/webui/models"
        )
        grants = by_id[base].get("access_grants")
        assert (
            grants
            and grants[0]["principal_id"] == "*"
            and grants[0]["permission"] == "read"
        )


def test_hearth_prompt_says_when_to_use_the_recording_tools():
    system = load(ROOT / "hearth/webui/models/hearth.json")["params"]["system"]
    for tool in ("clean_audio", "separate_sound", "who_spoke_when", "transcribe_audio"):
        assert tool in system
    assert len(system.split()) < 250


def test_hearth_prompt_says_when_to_make_a_conversation():
    system = load(ROOT / "hearth/webui/models/hearth.json")["params"]["system"]
    assert "generate_conversation" in system
    assert len(system.split()) < 250
