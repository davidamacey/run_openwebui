"""The optional overlay that puts OpenProcessor's api on Hearth's network, and the hearth.sh command that applies it."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from conftest import ROOT, make_models_root


def test_overlay_aliases_the_api_on_the_external_hearth_network():
    spec = yaml.safe_load((ROOT / "compose/hearth-photos.yaml").read_text())
    assert list(spec["services"]) == ["api"]
    assert spec["services"]["api"]["networks"]["oi_net"]["aliases"] == [
        "openprocessor-api"
    ]
    assert spec["networks"]["oi_net"] == {
        "external": True,
        "name": "run_openwebui_oi_net",
    }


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

    def run(*args, photos="1", directory=str(op)):
        lines = [
            "HEARTH_API_KEY=api",
            f"HEARTH_DATA={tmp_path / 'data'}",
            "HEARTH_PROFILE=home",
            f"HEARTH_MODELS_ROOT={models}",
        ]
        if photos is not None:
            lines.append(f"HEARTH_PHOTOS={photos}")
        lines.append(f"HEARTH_PHOTOS_DIR={directory}")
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


def test_photos_up_merges_the_overlay_into_openprocessors_compose_for_its_api_only(
    hearth,
):
    result, calls = hearth("photos", "up")
    assert result.returncode == 0, result.stderr
    compose = [c for c in calls if c.startswith("compose")]
    assert len(compose) == 1 and "up -d --no-deps api" in compose[0]
    assert f"-f {hearth.op}/docker-compose.yml" in compose[0]
    assert "compose/hearth-photos.yaml" in compose[0]
    assert any(c.startswith("network inspect run_openwebui_oi_net") for c in calls)


@pytest.mark.parametrize("photos", [None, "0", ""])
def test_photos_is_refused_unless_it_is_switched_on(hearth, photos):
    result, calls = hearth("photos", "up", photos=photos)
    assert result.returncode != 0 and "HEARTH_PHOTOS=1" in result.stderr
    assert calls == []


def test_a_wrong_openprocessor_folder_is_refused_before_docker_runs(hearth, tmp_path):
    result, calls = hearth("photos", "up", directory=str(tmp_path / "nowhere"))
    assert result.returncode != 0 and "OpenProcessor checkout" in result.stderr
    assert calls == []


def test_hearths_own_up_never_includes_the_photos_overlay(hearth):
    result, calls = hearth("up")
    assert result.returncode == 0, result.stderr
    assert not [c for c in calls if "hearth-photos" in c]
