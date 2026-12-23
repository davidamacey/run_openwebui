"""The optional overlay that puts OpenProcessor's api on Hearth's network, and the hearth.sh command that applies it."""

from __future__ import annotations

import pytest
import yaml
from conftest import ROOT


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
