from __future__ import annotations

import copy
import json

import pytest
from conftest import REGISTRY, make_models_root
from hearth_gateway.registry import (
    RegistryError,
    active_profile,
    availability,
    gpu_utilization,
    load_registry,
    validate,
)

EXPECTED_IDS = {
    "muse-glimmer-gptq",
    "docling",
    "flux-3-image-klein",
    "flux-2-klein-4b",
    "flux-2-klein-9b",
    "flux-2-dev",
    "qwen-image-2512",
    "ltx-2.5-distilled",
}


def test_committed_registry_is_valid_and_has_the_planned_entries(registry):
    assert EXPECTED_IDS <= set(registry["models"])
    assert {"one-card", "two-card", "home"} == set(registry["profiles"])


def test_every_started_model_is_unmeasured_until_the_wave(registry):
    started = [
        m
        for m in registry["models"].values()
        if m["route"] != "static" or m["kind"] == "speech"
    ]
    assert started and all(m["measured"] is False for m in started)


def test_speech_models_are_a_list_of_entries_on_the_third_gpu(registry):
    speech = {i: m for i, m in registry["models"].items() if m["kind"] == "speech"}
    assert {"kokoro", "vibevoice", "f5-tts", "qwen3-tts", "fish-speech-s2"} <= set(
        speech
    )
    assert all(
        m["placement"]["home"]["gpu"] == 1 and "status_url" in m and "voices_url" in m
        for m in speech.values()
    )


VOCAB = {
    "speech": {
        "voice-cloning",
        "streaming",
        "multilingual",
        "expressive",
        "multi-speaker",
        "long-form",
        "low-latency",
    },
    "image": {"text-in-image", "editing", "multi-reference", "photoreal", "fast"},
    "video": {"text-to-video", "image-to-video", "audio", "long-clip", "hd"},
    "transcription": {"timestamps", "diarization", "multilingual", "streaming"},
}


def test_every_image_video_and_speech_entry_has_capabilities_from_the_vocabulary(
    registry,
):
    for model_id, spec in registry["models"].items():
        if spec["kind"] in VOCAB:
            assert spec["capabilities"], model_id
            assert set(spec["capabilities"]) <= VOCAB[spec["kind"]], model_id
            assert (
                spec["summary"] and spec["best_for"] and "\n" not in spec["best_for"]
            ), model_id
            assert isinstance(spec["home_use_only"], bool), model_id


def test_a_capability_outside_the_vocabulary_is_rejected(registry):
    registry["models"]["flux-3-image-klein"]["capabilities"] = ["teleport"]
    with pytest.raises(RegistryError, match="teleport"):
        validate(registry)


def test_a_capability_of_another_kind_is_rejected(registry):
    registry["models"]["flux-3-image-klein"]["capabilities"] = ["voice-cloning"]
    with pytest.raises(RegistryError, match="voice-cloning"):
        validate(registry)


def test_image_entry_without_best_for_is_rejected(registry):
    del registry["models"]["qwen-image-2512"]["best_for"]
    with pytest.raises(RegistryError, match="best_for"):
        validate(registry)


def test_speech_entry_needs_a_voice_source(registry):
    del registry["models"]["kokoro"]["voices_url"]
    with pytest.raises(RegistryError, match="voices_url"):
        validate(registry)


def test_schema_rejects_unknown_key_on_a_model(registry):
    registry["models"]["flux-3-image-klein"]["surprise"] = 1
    with pytest.raises(RegistryError, match="surprise"):
        validate(registry)


def test_schema_rejects_unknown_top_level_key(registry):
    registry["extra"] = True
    with pytest.raises(RegistryError, match="extra"):
        validate(registry)


def test_swap_model_without_ttl_is_rejected(registry):
    del registry["models"]["flux-3-image-klein"]["ttl_s"]
    with pytest.raises(RegistryError, match="ttl_s"):
        validate(registry)


def test_default_must_name_a_model_of_that_kind(registry):
    registry["defaults"]["image"] = "ltx-2.5-distilled"
    with pytest.raises(RegistryError, match="video model"):
        validate(registry)


def test_pool_must_sit_on_the_placement_gpu(registry):
    registry["models"]["flux-3-image-klein"]["placement"]["two-card"]["gpu"] = 0
    with pytest.raises(RegistryError, match="not on gpu 0"):
        validate(registry)


def test_missing_checksum_file_marks_the_model_unavailable(tmp_path, registry):
    root = make_models_root(tmp_path, registry, finished=False)
    result = {
        a.id: a
        for a in availability(registry, "one-card", {"HEARTH_MODELS_ROOT": str(root)})
    }
    assert not result["flux-3-image-klein"].available
    assert "no checksum" in result["flux-3-image-klein"].reason


def test_missing_weights_folder_marks_the_model_unavailable(tmp_path, registry):
    result = {
        a.id: a
        for a in availability(
            registry, "one-card", {"HEARTH_MODELS_ROOT": str(tmp_path)}
        )
    }
    assert result["flux-2-dev"].reason == "weights are not downloaded yet"


def test_finished_downloads_are_available(tmp_path, registry):
    root = make_models_root(tmp_path, registry)
    result = {
        a.id: a
        for a in availability(registry, "one-card", {"HEARTH_MODELS_ROOT": str(root)})
    }
    assert (
        result["flux-3-image-klein"].available and result["ltx-2.5-distilled"].available
    )


def test_model_larger_than_its_pool_is_unavailable(tmp_path, registry):
    registry["models"]["qwen-image-2512"]["placement"]["one-card"]["vram_mb"] = 30000
    root = make_models_root(tmp_path, registry)
    result = {
        a.id: a
        for a in availability(registry, "one-card", {"HEARTH_MODELS_ROOT": str(root)})
    }
    assert not result["qwen-image-2512"].available
    assert "15360" in result["qwen-image-2512"].reason


def test_video_without_placement_says_it_needs_the_second_gpu(tmp_path, registry):
    del registry["models"]["ltx-2.5-distilled"]["placement"]["one-card"]
    root = make_models_root(tmp_path, registry)
    result = {
        a.id: a
        for a in availability(registry, "one-card", {"HEARTH_MODELS_ROOT": str(root)})
    }
    assert result["ltx-2.5-distilled"].reason == "video needs the second GPU"


def test_speech_has_no_placement_outside_home(tmp_path, registry):
    root = make_models_root(tmp_path, registry)
    result = {
        a.id: a
        for a in availability(registry, "one-card", {"HEARTH_MODELS_ROOT": str(root)})
    }
    assert not result["kokoro"].available


def test_active_profile_comes_from_env_and_defaults_to_one_card(registry):
    assert active_profile(registry, {}) == "one-card"
    assert active_profile(registry, {"HEARTH_PROFILE": "home"}) == "home"
    with pytest.raises(RegistryError, match="unknown profile"):
        active_profile(registry, {"HEARTH_PROFILE": "nope"})


def test_gpu_utilization_rounds_up_to_two_decimals(registry):
    assert gpu_utilization(registry, 0, 15360) == 0.32
    assert gpu_utilization(registry, 2, 100000) == 1.0


def test_load_registry_reports_a_broken_file(tmp_path):
    bad = tmp_path / "r.yaml"
    bad.write_text(json.dumps({"version": 2}))
    with pytest.raises(RegistryError):
        load_registry(bad)


def test_validate_does_not_mutate_input(registry):
    before = copy.deepcopy(registry)
    validate(registry)
    assert registry == before and REGISTRY.is_file()


def test_transcription_entry_exists_and_needs_a_service_url(registry):
    spec = registry["models"]["whisper-1"]
    assert (
        spec["kind"] == "transcription"
        and registry["defaults"]["transcription"] == "whisper-1"
    )
    del spec["base_url"]
    with pytest.raises(RegistryError, match="base_url"):
        validate(registry)


AUDIO_WORDS = {
    "denoise",
    "speech-enhancement",
    "diarization",
    "speech-detection",
    "silence-trim",
    "split-at-pauses",
    "speaker-embeddings",
    "overlap-detection",
    "separation",
    "text-prompted-isolation",
    "sound-event-tagging",
    "labelling",
    "speech-emotion",
    "transcription",
    "word-timestamps",
    "multilingual",
}


def test_openaudio_is_one_static_entry_that_needs_no_gpu_of_ours(registry):
    entry = registry["models"]["openaudio"]
    assert entry["kind"] == "audio-processing" and entry["route"] == "static"
    assert entry["status_url"] == "http://openaudio-api:8080/v1/status"
    assert set(entry["capabilities"]) <= AUDIO_WORDS
    assert {"denoise", "diarization", "separation", "transcription"} <= set(
        entry["capabilities"]
    )
    assert set(entry["placement"]) == {"one-card", "two-card", "home"}
    assert all(p == {"gpu": None, "vram_mb": 0} for p in entry["placement"].values())


def test_openaudio_is_available_in_every_profile(registry):
    for profile in registry["profiles"]:
        avail = {a.id: a for a in availability(registry, profile, {})}
        assert avail["openaudio"].available, profile


def test_the_schema_accepts_every_audio_processing_word(registry):
    registry["models"]["openaudio"]["capabilities"] = sorted(AUDIO_WORDS)
    assert validate(registry) is None


def test_audio_processing_rejects_a_word_of_another_kind(registry):
    registry["models"]["openaudio"]["capabilities"] = ["voice-cloning"]
    with pytest.raises(RegistryError, match="voice-cloning"):
        validate(registry)


def test_audio_processing_needs_a_status_url(registry):
    del registry["models"]["openaudio"]["status_url"]
    with pytest.raises(RegistryError, match="status_url"):
        validate(registry)


def test_a_placement_without_a_gpu_is_only_for_audio_processing(registry):
    registry["models"]["kokoro"]["placement"]["home"] = {"gpu": None, "vram_mb": 0}
    with pytest.raises(RegistryError, match="gpu"):
        validate(registry)
