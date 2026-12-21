from __future__ import annotations

import copy
from pathlib import Path

import pytest
from hearth_gateway.registry import load_registry
from hearth_gateway.render import render_all
from hearth_gateway.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "hearth" / "registry.yaml"
SCHEMA = ROOT / "hearth" / "registry.schema.json"
API_KEY = "test-key"


@pytest.fixture
def registry() -> dict:
    return copy.deepcopy(load_registry(REGISTRY))


def make_models_root(tmp_path: Path, data: dict, finished: bool = True) -> Path:
    """A fake models folder with every started model's weights folder and, if `finished`, its checksum file."""
    root = tmp_path / "models"
    for spec in data["models"].values():
        if spec["route"] == "static":
            continue
        folder = root / spec["weights"]
        folder.mkdir(parents=True)
        if finished:
            (folder.parent / f"{folder.name}.sha256").write_text("x")
    return root


@pytest.fixture
def stack(tmp_path: Path, registry: dict):
    """Rendered files for the `home` profile in tmp_path and gateway settings pointing at them."""
    root = make_models_root(tmp_path, registry)
    env = {"HEARTH_MODELS_ROOT": str(root)}
    generated = tmp_path / "generated"
    generated.mkdir()
    for name, text in render_all(registry, "home", env).items():
        (generated / name).write_text(text)
    settings = Settings(
        api_key=API_KEY,
        swap_url="http://hearth-swap:8080",
        registry_path=REGISTRY,
        schema_path=SCHEMA,
        generated_dir=generated,
        data_dir=tmp_path / "data",
        profile="home",
    )
    return settings


AUTH = {"Authorization": f"Bearer {API_KEY}"}
