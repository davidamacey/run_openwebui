"""The home sign-in gate on Hearth's side: compose/hearth-sso.yaml and HEARTH_SSO=1 in scripts/hearth.sh."""

from __future__ import annotations

import pytest
import yaml
from conftest import ROOT

OVERLAY = ROOT / "compose/hearth-sso.yaml"
SECRET = "gate/secrets/gate_secret/hearth"
SSO = [
    "HEARTH_SSO=1",
    "HEARTH_PUBLIC_URL=https://hearth.home.example.test",
    "HEARTH_GATE_LOGOUT_URL=https://auth.home.example.test/logout",
]


class ComposeLoader(yaml.SafeLoader):
    """Reads compose's !override tag as the plain list it tags."""


ComposeLoader.add_constructor(
    "!override", lambda loader, node: loader.construct_sequence(node)
)


def overlay() -> dict:
    return yaml.load(OVERLAY.read_text(), Loader=ComposeLoader)


def test_overlay_trusts_the_gates_identity_headers_and_never_a_role_header():
    environment = overlay()["services"]["open-webui"]["environment"]
    assert environment == {
        "WEBUI_SESSION_COOKIE_SECURE": "true",
        "WEBUI_AUTH_COOKIE_SECURE": "true",
        "WEBUI_AUTH_TRUSTED_EMAIL_HEADER": "Remote-Email",
        "WEBUI_AUTH_TRUSTED_NAME_HEADER": "Remote-Name",
        "WEBUI_AUTH_TRUSTED_GROUPS_HEADER": "Remote-Groups",
        "WEBUI_AUTH_TRUSTED_SECRET_FILE": "/run/secrets/gate_secret",
        "WEBUI_AUTH_SIGNOUT_REDIRECT_URL": (
            "${HEARTH_GATE_LOGOUT_URL:?set HEARTH_GATE_LOGOUT_URL in .env}"
        ),
        "ENABLE_PASSWORD_AUTH": "true",
        "MFA_ALLOW_TRUSTED_HEADER_BYPASS": "true",
    }


def test_overlay_mounts_the_gates_secret_for_hearth_as_a_compose_secret():
    spec = overlay()
    assert spec["services"]["open-webui"]["secrets"] == ["gate_secret"]
    assert spec["secrets"] == {"gate_secret": {"file": f"./{SECRET}"}}


def test_overlay_leaves_only_the_gate_network_and_a_loopback_port():
    spec = overlay()
    service = spec["services"]["open-webui"]
    # Without !override compose appends, and the home-network port would stay published.
    assert "ports: !override" in OVERLAY.read_text()
    assert service["ports"] == ["127.0.0.1:${HEARTH_PORT:-8010}:8080"]
    assert service["networks"] == ["oi_net", "homelab_gate"]
    assert spec["networks"] == {"homelab_gate": {"external": True}}


def write_secret(tmp_path, text: str = "s" * 64) -> None:
    path = tmp_path / "repo" / SECRET
    path.parent.mkdir(parents=True)
    path.write_text(text)


def ups(calls: list[str]) -> list[str]:
    return [c for c in calls if c.startswith("compose") and " up " in c]


def test_up_with_the_gate_adds_the_overlay(hearth, tmp_path):
    write_secret(tmp_path)
    result, calls = hearth("up", extra=SSO)
    assert result.returncode == 0, result.stderr
    (up,) = ups(calls)
    assert "-f compose/hearth-sso.yaml" in up


@pytest.mark.parametrize("value", [[], ["HEARTH_SSO=0"], ["HEARTH_SSO="]])
def test_the_gate_is_off_unless_asked(hearth, value):
    result, calls = hearth("up", extra=value)
    assert result.returncode == 0, result.stderr
    (up,) = ups(calls)
    assert "hearth-sso" not in up


@pytest.mark.parametrize("secret", [None, ""], ids=["missing", "empty"])
def test_up_refuses_the_gate_without_its_secret_file(hearth, tmp_path, secret):
    if secret is not None:
        write_secret(tmp_path, secret)
    result, calls = hearth("up", extra=SSO)
    assert result.returncode != 0 and SECRET in result.stderr
    assert calls == []


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        ("HEARTH_PUBLIC_URL=http://hearth.example.test:8010", "https://"),
        ("HEARTH_GATE_LOGOUT_URL=", "HEARTH_GATE_LOGOUT_URL"),
    ],
)
def test_up_refuses_the_gate_with_a_wrong_address(hearth, tmp_path, changed, named):
    write_secret(tmp_path)
    name = changed.partition("=")[0]
    lines = [line for line in SSO if not line.startswith(f"{name}=")]
    result, calls = hearth("up", extra=[*lines, changed])
    assert result.returncode != 0 and named in result.stderr
    assert calls == []


def test_up_refuses_an_image_that_would_trust_the_headers_from_anyone(hearth, tmp_path):
    """An Open WebUI without the secret check ignores the setting and believes every sender."""
    write_secret(tmp_path)
    (tmp_path / "bin/docker").write_text(
        '#!/bin/sh\necho "$*" >> "$FAKE_DOCKER_LOG"\n[ "$1" != run ]\n'
    )
    result, calls = hearth("up", extra=SSO)
    assert result.returncode != 0 and "WEBUI_AUTH_TRUSTED_SECRET_FILE" in result.stderr
    assert ups(calls) == []
    assert not [c for c in calls if c.startswith("rm")]
