"""`hearth.sh transcripts up|down`: OpenTranscribe's backend container joins Hearth's network under the tool's alias."""

from __future__ import annotations

import pytest

ON = ("HEARTH_TRANSCRIPTS=1",)


def test_up_connects_the_backend_container_to_hearths_network_with_the_alias(hearth):
    result, calls = hearth("transcripts", "up", extra=ON)
    assert result.returncode == 0, result.stderr
    connect = [c for c in calls if c.startswith("network connect")]
    assert connect == [
        "network connect --alias opentranscribe-api run_openwebui_oi_net opentranscribe-backend"
    ]
    assert any(c.startswith("network inspect run_openwebui_oi_net") for c in calls)
    assert not [c for c in calls if c.startswith("compose")]


def test_the_container_name_can_be_changed_in_the_env_file(hearth):
    result, calls = hearth(
        "transcripts", "up", extra=(*ON, "HEARTH_TRANSCRIPTS_CONTAINER=ot-backend-2")
    )
    assert result.returncode == 0, result.stderr
    assert calls[-1].endswith("run_openwebui_oi_net ot-backend-2")


def test_up_leaves_a_container_alone_that_already_has_the_alias(hearth, tmp_path):
    # OpenTranscribe's compose file may declare the network itself; a second connect is an error in Docker.
    (tmp_path / "bin" / "docker").write_text(
        '#!/bin/sh\necho "$*" >> "$FAKE_DOCKER_LOG"\n[ "$1" = ps ] && echo abc123\n'
        '[ "$1" = inspect ] && echo "/opentranscribe-backend backend opentranscribe-api"\nexit 0\n'
    )
    result, calls = hearth("transcripts", "up", extra=ON)
    assert result.returncode == 0, result.stderr
    assert "already" in result.stdout
    assert not [c for c in calls if c.startswith("network connect")]


def test_up_adds_no_second_holder_when_opentranscribes_forwarder_has_the_name(
    hearth, tmp_path
):
    # With APPS_NETWORK set, a forwarder holds the alias and the backend stays off Hearth's network.
    (tmp_path / "bin" / "docker").write_text(
        '#!/bin/sh\necho "$*" >> "$FAKE_DOCKER_LOG"\n[ "$1" = ps ] && echo abc123\n'
        'case "$*" in "inspect "*abc123) echo "/ot-apps-forwarder-1 opentranscribe-api apps-forwarder" ;; esac\nexit 0\n'
    )
    result, calls = hearth("transcripts", "up", extra=ON)
    assert result.returncode == 0, result.stderr
    assert "ot-apps-forwarder-1 already answers" in result.stdout
    assert not [c for c in calls if c.startswith("network connect")]


def test_down_disconnects_it_again(hearth):
    result, calls = hearth("transcripts", "down", extra=ON)
    assert result.returncode == 0, result.stderr
    assert "network disconnect run_openwebui_oi_net opentranscribe-backend" in calls


@pytest.mark.parametrize(
    "extra", [(), ("HEARTH_TRANSCRIPTS=0",), ("HEARTH_TRANSCRIPTS=",)]
)
def test_it_is_refused_unless_switched_on(hearth, extra):
    result, calls = hearth("transcripts", "up", extra=extra)
    assert result.returncode != 0 and "HEARTH_TRANSCRIPTS=1" in result.stderr
    assert calls == []


def test_a_container_name_that_is_not_a_name_is_refused_before_docker_runs(hearth):
    result, calls = hearth(
        "transcripts", "up", extra=(*ON, "HEARTH_TRANSCRIPTS_CONTAINER=a b;rm")
    )
    assert result.returncode != 0 and "container" in result.stderr
    assert calls == []


def test_hearths_own_up_never_touches_opentranscribe(hearth):
    result, calls = hearth("up", extra=ON)
    assert result.returncode == 0, result.stderr
    assert not [c for c in calls if "opentranscribe" in c]
