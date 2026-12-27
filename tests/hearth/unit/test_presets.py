"""Static checks on the Hearth model presets and the tool files they reference."""

import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODELS = sorted((ROOT / "hearth/webui/models").glob("*.json"))
PRESETS = [p for p in MODELS if json.loads(p.read_text()).get("base_model_id")]
TOOLS = ROOT / "hearth/webui/tools"
CLONE = Path(os.environ.get("HEARTH_WEBUI_REPO", "/mnt/nvm/repos/open-webui"))
CLAUDE = "claude-haiku-5-5"
BASES = [
    ROOT / f"hearth/webui/models/{name}.json" for name in (CLAUDE, "muse-glimmer-gptq")
]
KIDS = ROOT / "hearth/webui/models/hearth-kids.json"


def load(path):
    return json.loads(path.read_text())


def test_presets_exist():
    assert {p.stem for p in MODELS} >= {"hearth", "hearth-code", "hearth-kids"}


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
def test_system_prompt_under_270_words(path):
    assert len(load(path)["params"]["system"].split()) < 270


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
        "web_search",
    ]
    assert preset["meta"]["toolIds"] == [
        "hearth_switchboard",
        "hearth_conversation",
        "hearth_recordings",
        "hearth_photos",
        "hearth_transcripts",
        "hearth_camera",
        "hearth_opensuite",
        "hearth_documents",
        "hearth_sounds",
    ]
    assert "OpenSuite tool" in system and "which apps are up" in system
    assert "search_documents" in system and "cite [title p. N]" in system
    assert "photo tools" in system and "answer only from them" in system
    assert "transcript tools" in system and "share links" in system
    assert preset["params"]["function_calling"] == "native"
    assert len(preset["meta"]["suggestion_prompts"]) == 4


@pytest.mark.parametrize(
    ("name", "effort"),
    [("hearth", "low"), ("hearth-kids", "low"), ("hearth-code", "medium")],
)
def test_presets_run_on_claude_haiku(name, effort):
    preset = load(ROOT / f"hearth/webui/models/{name}.json")
    assert preset["base_model_id"] == CLAUDE
    assert preset["params"]["reasoning_effort"] == effort


@pytest.mark.parametrize("path", MODELS, ids=lambda p: p.stem)
def test_no_preset_sends_sampling_settings(path):
    """Claude Haiku 5.5 answers 400 to a temperature, top_p or top_k."""
    assert not {"temperature", "top_p", "top_k"} & set(load(path)["params"])


def readers(path):
    """The group names that may read a model; anything but a group read grant fails."""
    grants = load(path)["access_grants"]
    assert all(
        g["principal_type"] == "group" and g["permission"] == "read" for g in grants
    )
    return sorted(g["principal_id"] for g in grants)


@pytest.mark.parametrize("name", ["hearth", "hearth-code"])
def test_adult_presets_are_readable_by_family_only(name):
    assert readers(ROOT / f"hearth/webui/models/{name}.json") == ["Family"]


def test_kids_and_code_presets_get_no_photo_or_transcript_tool():
    for path in (KIDS, ROOT / "hearth/webui/models/hearth-code.json"):
        text = path.read_text()
        assert "hearth_photos" not in text and "find_photos" not in text
        assert "hearth_transcripts" not in text and "find_transcripts" not in text
        assert "hearth_camera" not in text and "house_status" not in text


def test_hearth_kids_is_readable_by_family_and_kids():
    assert readers(KIDS) == ["Family", "Kids"]


def test_code_preset_has_no_creative_defaults():
    preset = load(ROOT / "hearth/webui/models/hearth-code.json")
    assert not preset["meta"].get("defaultFeatureIds")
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


def test_every_base_model_is_registered_and_readable_by_its_presets_groups():
    """Open WebUI refuses a preset for a non-admin unless they can also read its base model's row."""
    by_id = {load(p)["id"]: p for p in MODELS}
    for path in PRESETS:
        base = load(path)["base_model_id"]
        assert base in by_id, (
            f"{path.stem}: base model {base} has no file in hearth/webui/models"
        )
        assert set(readers(path)) <= set(readers(by_id[base]))


def test_hearth_prompt_says_when_to_use_the_recording_tools():
    system = load(ROOT / "hearth/webui/models/hearth.json")["params"]["system"]
    for tool in ("clean_audio", "separate_sound", "who_spoke_when", "transcribe_audio"):
        assert tool in system
    assert len(system.split()) < 270


def test_hearth_prompt_says_when_to_make_a_conversation():
    system = load(ROOT / "hearth/webui/models/hearth.json")["params"]["system"]
    assert "generate_conversation" in system
    assert len(system.split()) < 270


def builtin_categories():
    """Every built-in tool category Open WebUI knows (read from source, not guessed)."""
    source = (CLONE / "backend/open_webui/utils/tools.py").read_text()
    found = set(re.findall(r"is_builtin_tool_enabled\('([a-z_]+)'", source))
    assert {"image_generation", "web_search", "tools", "models"} <= found
    return found


def assert_builtins_off_except(meta, allowed):
    """A category that is not named in builtinTools is on, so each must be named false."""
    for category in builtin_categories() - allowed:
        assert meta["builtinTools"].get(category) is False, category


@pytest.mark.checkout
def test_hearth_kids_makes_pictures_and_videos_and_nothing_else():
    preset = load(KIDS)
    meta = preset["meta"]
    assert preset["name"] == "Hearth Kids"
    assert preset["params"]["function_calling"] == "native"
    assert meta["defaultFeatureIds"] == ["image_generation", "video_generation"]
    assert "toolIds" not in meta
    for off in ("web_search", "code_interpreter", "memory"):
        assert meta["capabilities"][off] is False
    assert_builtins_off_except(
        meta,
        {"image_generation", "video_generation", "time", "files", "user_input"},
    )
    assert len(meta["suggestion_prompts"]) == 4


def test_hearth_kids_prompt_covers_child_safety():
    system = load(KIDS)["params"]["system"].lower()
    for words in (
        "child",
        "violent",
        "sexual",
        "frightening",
        "hateful",
        "dangerous",
        "picture and video prompts",
        "real, named people",
        "homework",
        "parent",
        "generate_image",
        "generate_video",
    ):
        assert words in system, words
    for tool in ("clone_voice", "generate_speech", "list_models", "turn_on_model"):
        assert tool not in system


@pytest.mark.checkout
@pytest.mark.parametrize("path", BASES, ids=lambda p: p.stem)
def test_the_base_model_opened_directly_is_guarded(path):
    """Kids must be able to read the base model, so it can be chosen by address (?model=)."""
    base = load(path)
    assert base["id"] == path.stem and base["base_model_id"] is None
    meta = base["meta"]
    system = base["params"]["system"].lower()
    for words in ("child", "violent", "sexual", "dangerous", "parent"):
        assert words in system, words
    for off in (
        "image_generation",
        "video_generation",
        "web_search",
        "code_interpreter",
        "memory",
    ):
        assert meta["capabilities"][off] is False
    assert base["params"]["function_calling"] == "native"
    assert meta["hidden"] is True
    assert_builtins_off_except(meta, {"time", "files", "user_input"})


def test_web_search_and_memory_are_on_in_hearth_only():
    """Open WebUI offers search_web and the memory tools when the model has the capability and the category
    (utils/tools.py); the right to use them is Family only (hearth_configure ADULT_PERMISSIONS)."""
    meta = load(ROOT / "hearth/webui/models/hearth.json")["meta"]
    for name in ("web_search", "memory"):
        assert meta["capabilities"][name] is True
        assert meta["builtinTools"][name] is True
    for other in ("hearth-kids", "hearth-code", CLAUDE, "muse-glimmer-gptq"):
        caps = load(ROOT / f"hearth/webui/models/{other}.json")["meta"]["capabilities"]
        assert caps["web_search"] is False, other


def test_hearth_prompt_says_when_to_make_music_and_sounds_and_to_keep_the_download_line():
    system = load(ROOT / "hearth/webui/models/hearth.json")["params"]["system"]
    for word in ("make_music", "make_sound_effect", "media_job", "Download"):
        assert word in system, word
    assert "<audio" not in system, "the page draws the player from the message's files"
    assert len(system.split()) < 270


@pytest.mark.parametrize("name", ["hearth-kids", "hearth-code"])
def test_only_the_family_preset_makes_sounds(name):
    text = (ROOT / f"hearth/webui/models/{name}.json").read_text()
    assert "hearth_sounds" not in text and "make_music" not in text
