"""Render the registry into the files each service reads. Pure functions: same input, same output."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from typing import Any

import yaml

from .registry import (
    Availability,
    availability,
    gpu_utilization,
    models_root,
    placement_for,
    plan_availability,
)

NETWORK = "run_openwebui_oi_net"
SWAP_URL = "http://hearth-swap:8080"
GATEWAY_URL = "http://hearth-gateway:8000"
SWAP_CONNECTION = "hearth-images"
VIDEO_CONNECTION = "hearth-video"
KEY_PLACEHOLDER = "${HEARTH_API_KEY}"
CONTAINER_PREFIX = "hearth-m-"
SWAP_ROUTES = ("swap", "gateway")
# gpu-lease (open-suite tools/gpu-lease): set at render time, the model command goes through the wrapper.
LEASE_ENV = "HEARTH_GPU_LEASE_DIR"
LEASE_WRAPPER = "hearth-model-run"
GPU_PLACEHOLDER = "@GPU@"
UTIL_PLACEHOLDER = "@GPU_UTIL@"


def container_name(model_id: str) -> str:
    return f"{CONTAINER_PREFIX}{model_id}"


def lease_gpus(
    data: dict[str, Any], profile: str, env: dict[str, str] | None = None
) -> list[int] | None:
    """Candidate GPUs for a lease, or None when leases are off (no HEARTH_GPU_LEASE_DIR or no lease_gpus)."""
    env = os.environ if env is None else env
    if not env.get(LEASE_ENV):
        return None
    return data["profiles"][profile].get("lease_gpus")


def model_cmd(
    data: dict[str, Any], model_id: str, profile: str, env: dict[str, str] | None = None
) -> str:
    """The `docker run` command llama-swap starts for one model (contract section 8).

    With leases on, hearth-model-run (hearth/swap) takes a lease first and fills in the GPU and its
    memory fraction; it releases the lease when `docker run` returns (cmdStop or a crash).
    """
    model = data["models"][model_id]
    place = placement_for(data, model_id, profile)
    lease = lease_gpus(data, profile, env)
    engine = data["engines"][model["engine"]]
    image = (
        f"{engine['image'].split(':')[0]}@{engine['digest']}"
        if engine.get("digest")
        else engine["image"]
    )
    weights = models_root(data, env) / model["weights"]
    parts = [
        "docker",
        "run",
        "--rm",
        "--init",
        "--pull",
        "never",
        "-e",
        "HF_HUB_OFFLINE=1",
        "--name",
        container_name(model_id),
        "--network",
        NETWORK,
        "--gpus",
        f'"device={GPU_PLACEHOLDER if lease else place["gpu"]}"',
        "--ipc",
        "host",
        "--log-opt",
        "max-size=50m",
        "--log-opt",
        "max-file=3",
        "--label",
        f"hearth.model={model_id}",
        "--label",
        "com.centurylinklabs.watchtower.enable=false",
        "-v",
        f"{weights}:/model:ro",
        "-v",
        f"${{env.HEARTH_CACHE_ROOT}}/{model_id}:/root/.cache/vllm",
    ]
    for mount in model["extra_mounts"]:
        parts += [
            "-v",
            f"{models_root(data, env) / mount['host']}:{mount['container']}:ro",
        ]
    for key, value in sorted(model["env"].items()):
        parts += ["-e", f"{key}={value}"]
    parts += [image, "vllm", "serve", "/model", "--omni"]
    parts += [
        "--gpu-memory-utilization",
        UTIL_PLACEHOLDER
        if lease
        else f"{gpu_utilization(data, place['gpu'], place['vram_mb']):.2f}",
    ]
    parts += ["--served-model-name", model_id, "--port", str(engine["port"])]
    parts += [*model["serve_args"], *place.get("extra_args", [])]
    if lease:
        name = container_name(model_id)
        parts = [
            LEASE_WRAPPER,
            "--holder",
            f"hearth:{model_id}",
            "--mib",
            str(place["vram_mb"]),
            "--gpus",
            ",".join(str(g) for g in lease),
            "--container",
            name,
            "--ready-url",
            f"http://{name}:{engine['port']}/health",
            "--",
            *parts,
        ]
    # The device value keeps its quotes for llama-swap's own parsing of the command line.
    return " ".join(
        p if p.startswith(('"', "${env.")) else shlex.quote(p) for p in parts
    )


def started_ids(data: dict[str, Any], avail: list[Availability]) -> list[str]:
    ok = {a.id for a in avail if a.available}
    return [
        m
        for m, spec in data["models"].items()
        if spec["route"] in SWAP_ROUTES and m in ok
    ]


def llama_swap_config(
    data: dict[str, Any],
    profile: str,
    avail: list[Availability],
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    pools = data["profiles"][profile]["pools"]
    models: dict[str, Any] = {}
    for model_id in started_ids(data, avail):
        model = data["models"][model_id]
        place = placement_for(data, model_id, profile)
        engine = data["engines"][model["engine"]]
        models[model_id] = {
            "name": model["name"],
            "cmd": model_cmd(data, model_id, profile, env),
            "cmdStop": f"docker stop -t 30 {container_name(model_id)}",
            "proxy": f"http://{container_name(model_id)}:{engine['port']}",
            "checkEndpoint": "/health",
            "ttl": model["ttl_s"],
            "unloadTimeout": 45,
            "capacities": {place["pool"]: place["vram_mb"]},
            "evict_cost": model["evict_cost"],
            "metadata": {"kind": model["kind"], "gpu": place["gpu"]},
        }
    return {
        "apiKeys": ["${env.HEARTH_API_KEY}"],
        "healthCheckTimeout": 900,
        "globalTTL": 0,
        "routing": {
            "router": {
                "use": "capacity",
                "settings": {"capacity": {"pools": dict(pools)}},
            }
        },
        "models": models,
    }


def _connection(
    conn_id: str, name: str, url: str, config: dict[str, Any]
) -> dict[str, Any]:
    return {
        "id": conn_id,
        "name": name,
        "type": "openai",
        "url": url,
        "key": KEY_PLACEHOLDER,
        "config": {
            "enable": True,
            "auth_type": "bearer",
            "access_grants": [
                {"principal_type": "user", "principal_id": "*", "permission": "read"}
            ],
            **config,
        },
    }


def webui_connections(
    data: dict[str, Any], profile: str, avail: list[Availability]
) -> dict[str, Any]:
    """Bodies for Open WebUI's `/api/v1/images/config/update` and `/api/v1/videos/config/update`."""
    ok = {a.id for a in avail if a.available}
    defaults = data["defaults"]
    image_ids = [
        m for m, s in data["models"].items() if s["kind"] == "image" and m in ok
    ]
    video_ids = [m for m, s in data["models"].items() if s["kind"] == "video"]
    image_default = (
        defaults["image"]
        if defaults["image"] in image_ids
        else (image_ids[0] if image_ids else None)
    )
    video_model = data["models"][defaults["video"]]["video"]
    image_size = data["models"][defaults["image"]].get("defaults", {}).get("size", "")
    images = {
        "ENABLE_IMAGE_GENERATION": True,
        "ENABLE_IMAGE_PROMPT_GENERATION": False,
        "ENABLE_IMAGE_EDIT": False,
        "IMAGE_GENERATION_DEFAULT_MODEL": f"{SWAP_CONNECTION}:{image_default}"
        if image_default
        else "",
        "IMAGE_EDIT_DEFAULT_MODEL": "",
        "IMAGE_CONNECTIONS": [
            _connection(
                SWAP_CONNECTION,
                "Hearth images",
                f"{SWAP_URL}/v1",
                {
                    "model_ids": image_ids,
                    "capabilities": {"image_generation": True, "image_edit": False},
                    "size": image_size,
                },
            )
        ],
    }
    videos = {
        "ENABLE_VIDEO_GENERATION": True,
        "VIDEO_GENERATION_DEFAULT_MODEL": f"{VIDEO_CONNECTION}:{defaults['video']}",
        "VIDEO_CONNECTIONS": [
            _connection(
                VIDEO_CONNECTION,
                "Hearth video",
                f"{GATEWAY_URL}/v1",
                {
                    "provider": "",
                    "model_ids": video_ids,
                    "size": video_model["default_size"],
                    "seconds": video_model["default_seconds"],
                    "fps": video_model["fps"],
                },
            )
        ],
    }
    return {
        "images": images,
        "videos": videos,
        "speech": _audio_section(data, "speech", ok),
        "transcription": _audio_section(data, "transcription", ok),
    }


def _audio_section(
    data: dict[str, Any], kind: str, ok: set[str]
) -> dict[str, Any] | None:
    """Open WebUI's OpenAI-style TTS or STT settings: the service URL, the key and the models that can run. None if no model can."""
    ids = [m for m, s in data["models"].items() if s["kind"] == kind and m in ok]
    if not ids:
        return None
    wanted = data["defaults"].get(kind)
    default = wanted if wanted in ids else ids[0]
    token_env = data["models"][default].get("token_env")
    return {
        "engine": "openai",
        "url": data["models"][default]["base_url"],
        # Each service has its own key; scripts/hearth_configure.py fills the placeholder.
        "key": f"${{{token_env}}}" if token_env else "",
        "model_ids": ids,
        "default_model": default,
    }


def profile_env(
    data: dict[str, Any], profile: str, env: dict[str, str] | None = None
) -> dict[str, str]:
    """Glimmer's settings for compose. HEARTH_GLIMMER_GPU and HEARTH_GLIMMER_GPU_UTIL in .env move it to another card
    when the profile's card is taken (the GPUs are shared with other projects)."""
    env = os.environ if env is None else env
    glimmer = data["profiles"][profile]["glimmer"]
    gpu = int(env.get("HEARTH_GLIMMER_GPU") or glimmer["gpu"])
    if str(gpu) not in {str(k) for k in data["gpus"]}:
        raise ValueError(
            f"HEARTH_GLIMMER_GPU={gpu}: no such GPU in the registry ({sorted(data['gpus'])})"
        )
    util = float(env.get("HEARTH_GLIMMER_GPU_UTIL") or glimmer["gpu_util"])
    if not 0.1 <= util <= 0.95:
        raise ValueError(
            f"HEARTH_GLIMMER_GPU_UTIL={util}: use a share between 0.1 and 0.95"
        )
    return {
        "GLIMMER_GPTQ_GPU": str(gpu),
        "GLIMMER_GPTQ_GPU_UTIL": str(util),
        "GLIMMER_GPTQ_MAX_LEN": str(glimmer["max_len"]),
        "GLIMMER_GPTQ_MAX_SEQS": str(glimmer["max_seqs"]),
        "HEARTH_GLIMMER_LAYERS": "+".join(glimmer["layers"]),
    }


def models_table(data: dict[str, Any]) -> str:
    """`docs/hearth_models.md`: every model in every profile. Uses the registry only, never the disk."""
    lines = [
        "# Hearth models",
        "",
        "Generated by `scripts/hearth_render.py --docs` from `hearth/registry.yaml`; do not edit.",
        "A cell is `GPU / MiB`; `no` means the model cannot start in that profile and the reason is shown below the table.",
        "`measured` is `yes` once the test wave filled the memory figure and the load time.",
        "Whether the weights are downloaded is checked when the stack starts (`availability.json`), not here.",
        "",
    ]
    profiles = list(data["profiles"])
    lines.append(
        "| Model | Kind | Route | Licence | "
        + " | ".join(profiles)
        + " | Load (s) | Measured |"
    )
    lines.append("|---|---|---|---|" + "---|" * len(profiles) + "---|---|")
    notes: list[str] = []
    for model_id, model in data["models"].items():
        cells = []
        for profile in profiles:
            place = placement_for(data, model_id, profile)
            plan = plan_availability(data, model_id, profile)
            if plan.available and place["gpu"] is None:
                cells.append("no GPU of ours")
            elif plan.available:
                cells.append(f"GPU {place['gpu']} / {place['vram_mb']}")
            else:
                cells.append("no")
                notes.append(f"- `{model_id}` in `{profile}`: {plan.reason}")
        load = model.get("expected_load_s") or "to measure"
        lines.append(
            f"| `{model_id}` | {model['kind']} | {model['route']} | {model['licence']} | "
            + " | ".join(cells)
            + f" | {load} | {'yes' if model['measured'] else 'no'} |"
        )
    if notes:
        lines += ["", "Why a cell says `no`:", "", *notes]
    for model_id, model in data["models"].items():
        if "shared_engine" in model:
            lines += [
                "",
                (
                    f"With `HEARTH_AUDIO_ENGINE=shared`, `{model_id}` runs on OpenTranscribe's audio engine and is "
                    "`no GPU of ours` in every profile: the card and its memory belong to OpenTranscribe."
                ),
            ]
    return "\n".join(lines) + "\n"


def render_all(
    data: dict[str, Any], profile: str, env: dict[str, str] | None = None
) -> dict[str, str]:
    """Every generated file as {filename: text}. Keys and formatting are stable, so a second run changes nothing."""
    avail = availability(data, profile, env)
    files = {
        "llama-swap.yaml": yaml.safe_dump(
            llama_swap_config(data, profile, avail, env), sort_keys=False, width=1000
        ),
        "availability.json": json.dumps([a.as_dict() for a in avail], indent=2) + "\n",
        "webui-connections.json": json.dumps(
            webui_connections(data, profile, avail), indent=2
        )
        + "\n",
        "profile.env": "".join(
            f"{k}={v}\n" for k, v in profile_env(data, profile, env).items()
        ),
    }
    return files


def write_files(files: dict[str, str], out_dir: Path) -> list[Path]:
    """Write atomically (temp file, then rename) so a watching llama-swap never reads half a file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in files.items():
        target = out_dir / name
        if target.is_file() and target.read_text(encoding="utf-8") == text:
            continue
        tmp = out_dir / f".{name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(target)
        written.append(target)
    return written
