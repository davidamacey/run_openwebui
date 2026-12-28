"""Load and validate the Hearth model registry and decide which models a profile can start."""

from __future__ import annotations

import copy
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "registry.schema.json"
DEFAULT_PROFILE = "one-card"
VIDEO_REASON = "video needs the second GPU"
# A default's name -> the kind its model must be, and for sound the thing it must do.
SOUND_DEFAULTS = {"music": "music", "sound_effect": "sound-effects"}


class RegistryError(ValueError):
    """The registry file is invalid."""


@dataclass(frozen=True)
class Availability:
    id: str
    available: bool
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "available": self.available, "reason": self.reason}


def load_schema(path: Path | None = None) -> dict[str, Any]:
    return json.loads((path or SCHEMA_PATH).read_text(encoding="utf-8"))


ENGINE_ENV = "HEARTH_AUDIO_ENGINE"
SHARED_ENGINE = "shared"


def validate(data: Any, schema: dict[str, Any] | None = None) -> None:
    """Schema check plus the cross references the schema cannot express."""
    validator = Draft202012Validator(schema or load_schema())
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [
            f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
            for e in errors
        ]
        raise RegistryError("; ".join(lines))
    _check_references(data)


def _check_lease_gpus(data: dict[str, Any]) -> None:
    for name, profile_spec in data["profiles"].items():
        for gpu in profile_spec.get("lease_gpus", []):
            if str(gpu) not in data["gpus"]:
                raise RegistryError(
                    f"profiles.{name}.lease_gpus: gpu {gpu} is not in gpus"
                )


def _check_connections(data: dict[str, Any]) -> None:
    seen: set[str] = set()
    for conn in data.get("connections", []):
        if "model" in conn and conn["model"] not in data["models"]:
            raise RegistryError(
                f"connections.{conn['id']}: unknown model {conn['model']!r}"
            )
        if conn["id"] in seen:
            raise RegistryError(f"connections: duplicate id {conn['id']!r}")
        seen.add(conn["id"])


def _check_default(name: str, model_id: str, model: dict[str, Any]) -> None:
    capability = SOUND_DEFAULTS.get(name)
    if model["kind"] != ("sound" if capability else name):
        raise RegistryError(f"defaults.{name}: {model_id!r} is a {model['kind']} model")
    if capability and capability not in model.get("capabilities", []):
        raise RegistryError(f"defaults.{name}: {model_id!r} cannot make {capability}")


def _check_references(data: dict[str, Any]) -> None:
    models = data["models"]
    for kind, model_id in data["defaults"].items():
        if model_id not in models:
            raise RegistryError(f"defaults.{kind}: unknown model {model_id!r}")
        _check_default(kind, model_id, models[model_id])
    _check_lease_gpus(data)
    _check_connections(data)
    for model_id, model in models.items():
        for profile, place in model["placement"].items():
            if profile not in data["profiles"]:
                raise RegistryError(
                    f"models.{model_id}.placement: unknown profile {profile!r}"
                )
            if place["gpu"] is None:
                continue
            if str(place["gpu"]) not in data["gpus"]:
                raise RegistryError(
                    f"models.{model_id}.placement.{profile}: gpu {place['gpu']} is not in gpus"
                )
            pool = place.get("pool")
            if model["route"] != "static" and pool is None:
                raise RegistryError(
                    f"models.{model_id}.placement.{profile}: a started model needs a pool"
                )
            if pool is not None:
                if pool not in data["profiles"][profile]["pools"]:
                    raise RegistryError(
                        f"models.{model_id}.placement.{profile}: pool {pool!r} is not in the profile"
                    )
                if int(pool[3:]) != place["gpu"]:
                    raise RegistryError(
                        f"models.{model_id}.placement.{profile}: pool {pool!r} is not on gpu {place['gpu']}"
                    )


def load_registry(path: Path, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    validate(data, schema)
    return data


def apply_audio_engine(
    data: dict[str, Any], env: dict[str, str] | None = None
) -> dict[str, Any]:
    """A copy of the registry as HEARTH_AUDIO_ENGINE leaves it.

    Empty (the default) keeps every entry as written. `shared` replaces the fields of each entry that has a
    `shared_engine` block with the block's own (a null field is removed): speech to text then runs on
    OpenTranscribe's audio engine.
    """
    env = os.environ if env is None else env
    choice = env.get(ENGINE_ENV, "")
    if choice not in ("", SHARED_ENGINE):
        raise RegistryError(
            f"{ENGINE_ENV}={choice!r}: leave it empty or set it to {SHARED_ENGINE}"
        )
    data = copy.deepcopy(data)
    if choice:
        for spec in data["models"].values():
            override = spec.pop("shared_engine", None)
            if override is None:
                continue
            spec.update(override)
            for key in [k for k, v in override.items() if v is None]:
                del spec[key]
            spec["on_shared_engine"] = True
    return data


def active_profile(data: dict[str, Any], env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    name = env.get(data["active_profile_env"]) or DEFAULT_PROFILE
    if name not in data["profiles"]:
        raise RegistryError(
            f"unknown profile {name!r}; choose one of {', '.join(data['profiles'])}"
        )
    return name


def models_root(data: dict[str, Any], env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("HEARTH_MODELS_ROOT") or data["models_root"])


def weights_path(
    data: dict[str, Any], model_id: str, env: dict[str, str] | None = None
) -> Path:
    return models_root(data, env) / data["models"][model_id]["weights"]


def placement_for(
    data: dict[str, Any], model_id: str, profile: str
) -> dict[str, Any] | None:
    return data["models"][model_id]["placement"].get(profile)


def plan_availability(
    data: dict[str, Any], model_id: str, profile: str
) -> Availability:
    """Availability from the registry alone: a placement exists and its memory fits the pool."""
    model = data["models"][model_id]
    place = placement_for(data, model_id, profile)
    if place is None:
        reason = (
            VIDEO_REASON
            if model["kind"] == "video"
            else f"no placement in the {profile} profile"
        )
        return Availability(model_id, False, reason)
    pool = place.get("pool")
    if pool is not None:
        limit = data["profiles"][profile]["pools"][pool]
        if place["vram_mb"] > limit:
            reason = (
                VIDEO_REASON
                if model["kind"] == "video"
                else f"needs {place['vram_mb']} MiB, the {pool} pool has {limit}"
            )
            return Availability(model_id, False, reason)
    return Availability(model_id, True, None)


def availability(
    data: dict[str, Any], profile: str, env: dict[str, str] | None = None
) -> list[Availability]:
    """Plan availability, the model's `enabled_by` switch, and the check that downloads finished
    (`<rev>.sha256` beside the weights folder)."""
    env = os.environ if env is None else env
    result = []
    for model_id, model in data["models"].items():
        planned = plan_availability(data, model_id, profile)
        switch = model.get("enabled_by")
        if planned.available and switch and env.get(switch) != "1":
            planned = Availability(model_id, False, f"switched off; set {switch}=1")
        if planned.available and model["route"] != "static":
            folder = weights_path(data, model_id, env)
            checksum = folder.parent / f"{folder.name}.sha256"
            if not folder.is_dir():
                planned = Availability(
                    model_id, False, "weights are not downloaded yet"
                )
            elif not checksum.is_file():
                planned = Availability(
                    model_id,
                    False,
                    "weights download is not finished (no checksum file)",
                )
        result.append(planned)
    return result


def gpu_utilization(data: dict[str, Any], gpu: int, vram_mb: int) -> float:
    """Explicit --gpu-memory-utilization for a model container: its budget over the card, rounded up to 0.01."""
    total = data["gpus"][str(gpu)]["total_mb"]
    return min(1.0, math.ceil(vram_mb / total * 100) / 100)
