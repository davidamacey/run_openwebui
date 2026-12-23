"""gate/compose.yaml, what git ignores, the settings example and scripts/gate.sh."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "gate/compose.yaml").read_text())
SERVICES = COMPOSE["services"]
# scripts/gate.sh computes these on every compose call.
SET_BY_GATE_SH = {"GATE_UID", "GATE_GID", "GATE_TRAEFIK_SHA", "GATE_AUTHELIA_SHA"}
ENTRY = re.compile(r"^(?:# )?([A-Z][A-Z0-9_]*)=", re.MULTILINE)


# --- compose -----------------------------------------------------------------------------------------------------


def test_images_are_pinned_by_tag_and_digest():
    assert set(SERVICES) == {"traefik", "authelia", "valkey", "whoami"}
    for name, service in SERVICES.items():
        assert re.search(r":[\w.-]+@sha256:[0-9a-f]{64}$", service["image"]), name


def test_every_service_is_locked_down():
    for name, service in SERVICES.items():
        assert service["user"] == "${GATE_UID:-1000}:${GATE_GID:-1000}", name
        assert service["read_only"] is True and service["cap_drop"] == ["ALL"], name
        assert service["security_opt"] == ["no-new-privileges:true"], name
        assert service["restart"] == "unless-stopped", name
        assert service["mem_limit"] and service["logging"]["options"]["max-size"], name
        assert "cap_add" not in service and "privileged" not in service, name
        assert "network_mode" not in service, name
        assert not any("docker.sock" in v for v in service.get("volumes", [])), name


def test_only_traefik_is_published_and_only_on_the_home_address():
    assert [n for n, s in SERVICES.items() if "ports" in s] == ["traefik"]
    for port in SERVICES["traefik"]["ports"]:
        assert port.startswith("${GATE_BIND_ADDR:?"), port


def test_authelia_and_valkey_are_reachable_from_traefik_only():
    assert SERVICES["authelia"]["networks"] == ["internal"]
    assert SERVICES["valkey"]["networks"] == ["internal"]
    assert COMPOSE["networks"]["internal"] == {"internal": True}
    assert COMPOSE["networks"]["gate"] == {"name": "homelab_gate", "external": True}
    on_internal = {n for n, s in SERVICES.items() if "internal" in s["networks"]}
    assert on_internal == {"traefik", "authelia", "valkey"}
    assert SERVICES["whoami"]["networks"] == ["gate"]


def test_secrets_reach_containers_as_files_never_as_values():
    for name, service in SERVICES.items():
        for key, value in service.get("environment", {}).items():
            if re.search(r"SECRET|TOKEN|KEY|PASSWORD", key):
                assert key.endswith("_FILE") and value.startswith("/run/secrets/"), (
                    name,
                    key,
                )
    assert all(s["file"].startswith("./secrets/") for s in COMPOSE["secrets"].values())


# --- git and settings --------------------------------------------------------------------------------------------


def test_settings_secrets_state_and_rendered_files_are_ignored_by_git():
    paths = [
        "gate/.env",
        "gate/secrets/session_secret",
        "gate/data/authelia/users_database.yml",
        "gate/.rendered/traefik/routes.yaml",
        "gate/apps.yaml",
    ]
    done = subprocess.run(
        ["git", "check-ignore", *paths],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.split() == paths


def test_the_example_lists_every_setting_and_nothing_nobody_reads():
    listed = ENTRY.findall((ROOT / "gate/.env.example").read_text())
    compose = (ROOT / "gate/compose.yaml").read_text()
    used = set(re.findall(r"(?<!\$)\$\{([A-Z_][A-Z0-9_]*)", compose))
    assert used - set(listed) - SET_BY_GATE_SH == set()
    readers = compose + "".join(
        (ROOT / "scripts" / n).read_text()
        for n in ("gate.py", "gate_render.py", "gate.sh")
    )
    assert [n for n in listed if not re.search(rf"\b{n}\b", readers)] == []
    assert len(listed) == len(set(listed))


# --- gate.sh -----------------------------------------------------------------------------------------------------


@pytest.fixture
def gate_sh(tmp_path):
    """scripts/gate.sh in a copy of the repo, with a fake docker and a fake python3 that record their calls."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/gate.sh", repo / "scripts")
    gate = repo / "gate"
    for folder in (
        "secrets",
        "data/authelia",
        ".rendered/authelia",
        ".rendered/traefik",
    ):
        (gate / folder).mkdir(parents=True)
    env_file = gate / ".env"
    env_file.write_text("GATE_DOMAIN=home.example.org\n")
    env_file.chmod(0o600)
    token = gate / "secrets/cf_dns_token"
    token.write_text("token\n")
    token.chmod(0o600)
    (gate / "data/authelia/users_database.yml").write_text("users: {}\n")
    (gate / ".rendered/authelia/configuration.yml").write_text("a: 1\n")
    (gate / ".rendered/traefik/traefik.yaml").write_text("b: 2\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    (bin_dir / "docker").write_text(
        f'#!/bin/sh\necho "docker $* sha=$GATE_AUTHELIA_SHA uid=$GATE_UID" >> "{log}"\n'
    )
    (bin_dir / "python3").write_text(f'#!/bin/sh\necho "python3 $*" >> "{log}"\n')
    for fake in bin_dir.iterdir():
        fake.chmod(0o755)

    def run(*args):
        log.write_text("")
        done = subprocess.run(
            ["bash", str(repo / "scripts/gate.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)},
        )
        return done, log.read_text().splitlines()

    run.gate = gate
    return run


def test_up_renders_first_and_marks_the_containers_with_their_configuration(gate_sh):
    done, calls = gate_sh("up")
    assert done.returncode == 0, done.stderr
    assert calls[0] == "python3 -I scripts/gate_render.py"
    assert calls[1].startswith(
        "docker compose -p hearth-gate --env-file gate/.env -f gate/compose.yaml up -d --wait"
    )
    first = re.search(r"sha=(\w+)", calls[1]).group(1)
    (gate_sh.gate / ".rendered/authelia/configuration.yml").write_text("a: 2\n")
    changed = re.search(r"sha=(\w+)", gate_sh("up")[1][1]).group(1)
    assert changed != first, "a changed configuration recreates Authelia"


@pytest.mark.parametrize(
    ("breakage", "message"),
    [
        (lambda g: (g / "secrets/cf_dns_token").unlink(), "cf_dns_token"),
        (lambda g: (g / "secrets/cf_dns_token").chmod(0o644), "mode 600"),
        (lambda g: (g / ".env").chmod(0o644), "mode 600"),
        (lambda g: (g / ".env").unlink(), "init"),
        (lambda g: (g / "data/authelia/users_database.yml").unlink(), "add-user"),
    ],
)
def test_up_refuses_and_starts_nothing(gate_sh, breakage, message):
    breakage(gate_sh.gate)
    done, calls = gate_sh("up")
    assert done.returncode != 0 and message in done.stderr
    assert not any(" up " in call for call in calls)


@pytest.mark.parametrize(
    ("command", "script"),
    [
        ("init", "gate.py init"),
        ("add-user", "gate.py add-user"),
        ("add-app", "gate.py add-app"),
        ("rotate", "gate.py rotate"),
        ("render", "gate_render.py"),
        ("check", "gate_check.py"),
    ],
)
def test_the_other_commands_go_to_their_script(gate_sh, command, script):
    done, calls = gate_sh(command)
    assert done.returncode == 0 and calls == [f"python3 -I scripts/{script}"]


def test_an_unknown_command_shows_the_help(gate_sh):
    done, calls = gate_sh("nope")
    assert done.returncode == 2 and "gate.sh init" in done.stderr and calls == []
