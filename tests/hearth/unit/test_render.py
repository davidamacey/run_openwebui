from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest
import yaml
from conftest import ROOT, make_models_root
from hearth_gateway.registry import availability
from hearth_gateway.render import (
    models_table,
    render_all,
    webui_connections,
    write_files,
)


@pytest.fixture
def env(tmp_path, registry):
    return {"HEARTH_MODELS_ROOT": str(make_models_root(tmp_path, registry))}


def _swap(registry, profile, env):
    return yaml.safe_load(render_all(registry, profile, env)["llama-swap.yaml"])


@pytest.mark.parametrize(
    ("profile", "pools", "gpu", "started"),
    [
        (
            "one-card",
            {"gpu0": 15360},
            0,
            {
                "flux-3-image-klein",
                "flux-2-klein-4b",
                "flux-2-klein-9b",
                "qwen-image-2512",
                "flux-2-dev",
                "ltx-2.5-distilled",
            },
        ),
        (
            "two-card",
            {"gpu2": 40960},
            2,
            {
                "flux-3-image-klein",
                "flux-2-klein-4b",
                "flux-2-klein-9b",
                "qwen-image-2512",
                "flux-2-dev",
                "ltx-2.5-distilled",
            },
        ),
        (
            "home",
            {"gpu2": 40960, "gpu1": 11264},
            2,
            {
                "flux-3-image-klein",
                "flux-2-klein-4b",
                "flux-2-klein-9b",
                "qwen-image-2512",
                "flux-2-dev",
                "ltx-2.5-distilled",
            },
        ),
    ],
)
def test_llama_swap_config_per_profile(registry, env, profile, pools, gpu, started):
    cfg = _swap(registry, profile, env)
    assert cfg["apiKeys"] == ["${env.HEARTH_API_KEY}"]
    assert cfg["healthCheckTimeout"] == 900 and cfg["globalTTL"] == 0
    assert cfg["routing"] == {
        "router": {"use": "capacity", "settings": {"capacity": {"pools": pools}}}
    }
    assert set(cfg["models"]) == started
    klein = cfg["models"]["flux-3-image-klein"]
    assert list(klein["capacities"]) == [f"gpu{gpu}"]
    assert klein["metadata"] == {"kind": "image", "gpu": gpu}
    assert klein["proxy"] == "http://hearth-m-flux-3-image-klein:8000"
    assert klein["cmdStop"] == "docker stop -t 30 hearth-m-flux-3-image-klein"
    assert (
        klein["checkEndpoint"],
        klein["ttl"],
        klein["unloadTimeout"],
        klein["evict_cost"],
    ) == ("/health", 600, 45, 10)


def test_cmd_has_every_flag_of_the_contract(registry, env):
    tokens = shlex.split(
        _swap(registry, "one-card", env)["models"]["ltx-2.5-distilled"]["cmd"]
    )
    joined = " ".join(tokens)
    for needle in (
        "--rm",
        "--init",
        "--pull never",
        "-e HF_HUB_OFFLINE=1",
        "--network run_openwebui_oi_net",
        "--ipc host",
        "--label hearth.model=ltx-2.5-distilled",
        "--label com.centurylinklabs.watchtower.enable=false",
        "/root/.cache/vllm",
        "vllm serve /model --omni",
        "--served-model-name ltx-2.5-distilled",
        "--model-class-name LTX2DistilledOneStagePipeline",
        "--vae-use-tiling",
        "--enable-layerwise-offload",
        '{"0":{"extras":{"ltx2_use_conv_vae":true}}}',
    ):
        assert needle in joined, needle
    assert "device=0" in tokens[tokens.index("--gpus") + 1]
    assert tokens[tokens.index("--gpu-memory-utilization") + 1] == "0.32"
    assert "vllm/vllm-omni@sha256:" in joined


def test_home_profile_runs_models_on_the_second_card(registry, env):
    tokens = shlex.split(
        _swap(registry, "home", env)["models"]["flux-3-image-klein"]["cmd"]
    )
    assert "device=2" in tokens[tokens.index("--gpus") + 1]


def test_unavailable_models_are_not_started(registry, tmp_path):
    cfg = _swap(registry, "one-card", {"HEARTH_MODELS_ROOT": str(tmp_path)})
    assert cfg["models"] == {}


def test_extra_mounts_and_env_reach_the_command(registry, env):
    spec = registry["models"]["flux-2-klein-4b"]
    spec["extra_mounts"] = [{"host": "video/side", "container": "/side"}]
    spec["env"] = {"FOO": "bar"}
    cmd = shlex.split(
        _swap(registry, "one-card", env)["models"]["flux-2-klein-4b"]["cmd"]
    )
    assert any(t.endswith("video/side:/side:ro") for t in cmd) and "FOO=bar" in cmd


def test_webui_connections_match_open_webui_config_models(registry, env):
    avail = availability(registry, "one-card", env)
    body = webui_connections(registry, "one-card", avail)
    images, videos = body["images"], body["videos"]
    assert set(images) == {
        "ENABLE_IMAGE_GENERATION",
        "ENABLE_IMAGE_PROMPT_GENERATION",
        "ENABLE_IMAGE_EDIT",
        "IMAGE_GENERATION_DEFAULT_MODEL",
        "IMAGE_EDIT_DEFAULT_MODEL",
        "IMAGE_CONNECTIONS",
    }
    assert set(videos) == {
        "ENABLE_VIDEO_GENERATION",
        "VIDEO_GENERATION_DEFAULT_MODEL",
        "VIDEO_CONNECTIONS",
    }
    (img,) = images["IMAGE_CONNECTIONS"]
    assert (img["id"], img["url"], img["key"]) == (
        "hearth-images",
        "http://hearth-swap:8080/v1",
        "${HEARTH_API_KEY}",
    )
    assert img["config"]["capabilities"] == {
        "image_generation": True,
        "image_edit": False,
    }
    assert img["config"]["access_grants"] == [
        {"principal_type": "user", "principal_id": "*", "permission": "read"}
    ]
    assert (
        images["IMAGE_GENERATION_DEFAULT_MODEL"] == "hearth-images:flux-3-image-klein"
    )
    (vid,) = videos["VIDEO_CONNECTIONS"]
    assert (vid["id"], vid["url"]) == ("hearth-video", "http://hearth-gateway:8000/v1")
    assert vid["config"]["model_ids"] == ["ltx-2.5-distilled"]
    assert (vid["config"]["seconds"], vid["config"]["size"], vid["config"]["fps"]) == (
        5,
        "960x544",
        24,
    )
    assert videos["VIDEO_GENERATION_DEFAULT_MODEL"] == "hearth-video:ltx-2.5-distilled"


def test_image_connection_lists_only_available_models_but_video_lists_all(
    registry, tmp_path
):
    avail = availability(registry, "one-card", {"HEARTH_MODELS_ROOT": str(tmp_path)})
    body = webui_connections(registry, "one-card", avail)
    assert body["images"]["IMAGE_CONNECTIONS"][0]["config"]["model_ids"] == []
    assert body["images"]["IMAGE_GENERATION_DEFAULT_MODEL"] == ""
    assert body["videos"]["VIDEO_CONNECTIONS"][0]["config"]["model_ids"] == [
        "ltx-2.5-distilled"
    ]


def test_profile_env_names_the_glimmer_layers(registry, env):
    text = render_all(registry, "two-card", env)["profile.env"]
    assert "HEARTH_GLIMMER_LAYERS=glimmer-gptq+glimmer-gptq-draft" in text
    assert (
        "GLIMMER_GPTQ_GPU_UTIL=0.86" in text and "GLIMMER_GPTQ_MAX_LEN=131072" in text
    )


def test_availability_file_lists_every_model(registry, env):
    rows = json.loads(render_all(registry, "one-card", env)["availability.json"])
    assert {r["id"] for r in rows} == set(registry["models"])
    assert all(set(r) == {"id", "available", "reason"} for r in rows)


def test_render_is_idempotent(registry, env, tmp_path):
    out = tmp_path / "out"
    first = write_files(render_all(registry, "home", env), out)
    second = write_files(render_all(registry, "home", env), out)
    assert len(first) == 4 and second == []
    assert not list(Path(out).glob(".*.tmp"))


def test_committed_models_table_matches_the_render():
    from hearth_gateway.registry import load_registry

    committed = (ROOT / "docs" / "hearth_models.md").read_text(encoding="utf-8")
    assert committed == models_table(load_registry(ROOT / "hearth" / "registry.yaml"))


def test_connections_file_has_speech_and_transcription_sections_for_the_configure_script(
    registry,
):
    avail = availability(registry, "home", {"HEARTH_MODELS_ROOT": "/nonexistent"})
    body = webui_connections(registry, "home", avail)
    assert body["speech"] == {
        "engine": "openai",
        "url": "http://open_speakers-backend:8080/v1",
        "key": "${OPENSPEAKERS_API_TOKEN}",
        "model_ids": ["kokoro", "vibevoice", "f5-tts", "qwen3-tts", "fish-speech-s2"],
        "default_model": "kokoro",
    }
    assert (
        body["transcription"]["model_ids"] == ["whisper-1"]
        and body["transcription"]["default_model"] == "whisper-1"
    )


def test_audio_sections_are_null_where_no_gpu_holds_them(registry):
    avail = availability(registry, "two-card", {"HEARTH_MODELS_ROOT": "/nonexistent"})
    body = webui_connections(registry, "two-card", avail)
    assert body["speech"] is None and body["transcription"] is None


def test_models_table_shows_openaudio_without_a_gpu_of_ours(registry):
    row = next(
        line
        for line in models_table(registry).splitlines()
        if line.startswith("| `openaudio`")
    )
    assert "audio-processing" in row and row.count("no GPU of ours") == 3


def test_profile_env_places_glimmer_on_the_registry_card(registry, env):
    text = render_all(registry, "one-card", env)["profile.env"]
    assert "GLIMMER_GPTQ_GPU=0\n" in text


def test_the_owner_can_move_glimmer_to_another_card(registry, env):
    moved = {**env, "HEARTH_GLIMMER_GPU": "2", "HEARTH_GLIMMER_GPU_UTIL": "0.85"}
    text = render_all(registry, "one-card", moved)["profile.env"]
    assert "GLIMMER_GPTQ_GPU=2\n" in text and "GLIMMER_GPTQ_GPU_UTIL=0.85\n" in text


@pytest.mark.parametrize(
    "bad", [{"HEARTH_GLIMMER_GPU": "7"}, {"HEARTH_GLIMMER_GPU_UTIL": "1.5"}]
)
def test_a_card_or_share_that_does_not_exist_is_refused(registry, env, bad):
    with pytest.raises(ValueError):
        render_all(registry, "one-card", {**env, **bad})


def test_the_glimmer_card_comes_from_the_environment_when_render_is_run(
    registry, env, monkeypatch
):
    # scripts/hearth.sh exports .env and scripts/hearth_render.py calls render_all without an env.
    monkeypatch.setenv("HEARTH_MODELS_ROOT", env["HEARTH_MODELS_ROOT"])
    monkeypatch.setenv("HEARTH_GLIMMER_GPU", "2")
    assert "GLIMMER_GPTQ_GPU=2\n" in render_all(registry, "one-card")["profile.env"]
