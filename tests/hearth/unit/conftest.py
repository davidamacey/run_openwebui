from __future__ import annotations

import copy
import shutil
import subprocess
import sys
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
    """Rendered files for the `home` profile, local chat on, in tmp_path and gateway settings pointing at them."""
    root = make_models_root(tmp_path, registry)
    env = {"HEARTH_MODELS_ROOT": str(root), "HEARTH_LOCAL_CHAT": "1"}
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


@pytest.fixture
def hearth(tmp_path, registry):
    repo = tmp_path / "repo"
    for part in ("scripts", "compose", "hearth"):
        shutil.copytree(
            ROOT / part,
            repo / part,
            ignore=shutil.ignore_patterns("generated", "__pycache__"),
        )
    shutil.copy(ROOT / "docker-compose.yaml", repo)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    log.touch()
    docker = bin_dir / "docker"
    docker.write_text('#!/bin/sh\necho "$*" >> "$FAKE_DOCKER_LOG"\n')
    docker.chmod(0o755)
    (bin_dir / "nvidia-smi").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "nvidia-smi").chmod(0o755)
    models = make_models_root(tmp_path, registry)
    op = tmp_path / "op"
    op.mkdir()
    (op / "docker-compose.yml").write_text("services: {}\n")

    def run(*args, photos="1", directory=str(op), extra=()):
        lines = [
            "HEARTH_API_KEY=api",
            f"HEARTH_DATA={tmp_path / 'data'}",
            "HEARTH_PROFILE=home",
            f"HEARTH_MODELS_ROOT={models}",
        ]
        if photos is not None:
            lines.append(f"HEARTH_PHOTOS={photos}")
        lines.append(f"HEARTH_PHOTOS_DIR={directory}")
        lines += extra
        (repo / ".env").write_text("\n".join(lines) + "\n")
        result = subprocess.run(
            ["bash", str(repo / "scripts/hearth.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env={
                "PATH": f"{bin_dir}:{Path(sys.executable).parent}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                "FAKE_DOCKER_LOG": str(log),
                "HEARTH_SUITE_DIR": str(tmp_path / "no-suite"),
            },
        )
        return result, log.read_text().splitlines()

    run.op = op
    return run
