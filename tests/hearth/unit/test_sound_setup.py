"""How scripts/hearth.sh gives the gateway the sound service's token."""

from __future__ import annotations

import pytest


def token_seen_by_compose(hearth, tmp_path, extra=()):
    """The token in the environment of a compose call, with docker replaced by a script that reports it."""
    docker = tmp_path / "bin" / "docker"
    docker.write_text(
        '#!/bin/sh\necho "token=$OPENSOUNDROOM_API_TOKEN" >> "$FAKE_DOCKER_LOG"\n'
    )
    assert hearth("render")[0].returncode == 0
    result, log = hearth("logs", "hearth-gateway", extra=extra)
    assert result.returncode == 0, result.stderr
    return log[-1]


@pytest.fixture
def sibling_token(tmp_path):
    path = tmp_path / "OpenSoundRoom" / "secrets" / "api_token"
    path.parent.mkdir(parents=True)
    path.write_text("from-the-checkout\n")
    return path


def test_the_token_comes_from_the_checkout_beside_this_one(
    hearth, tmp_path, sibling_token
):
    assert token_seen_by_compose(hearth, tmp_path) == "token=from-the-checkout"


def test_a_token_in_env_wins_over_the_file(hearth, tmp_path, sibling_token):
    seen = token_seen_by_compose(
        hearth, tmp_path, extra=("OPENSOUNDROOM_API_TOKEN=from-env",)
    )
    assert seen == "token=from-env"


def test_without_a_sound_app_the_token_is_empty(hearth, tmp_path):
    assert token_seen_by_compose(hearth, tmp_path) == "token="
