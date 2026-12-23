"""gate/compose.yaml, what git ignores, the settings example and scripts/gate.sh."""

from __future__ import annotations

import datetime as dt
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
SET_BY_GATE_SH = {
    "GATE_UID",
    "GATE_GID",
    "GATE_TRAEFIK_SHA",
    "GATE_AUTHELIA_SHA",
    "GATE_VALKEY_SHA",
}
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
    on_internal = {n for n, s in SERVICES.items() if "internal" in s["networks"]}
    assert on_internal == {"traefik", "authelia", "valkey"}


def test_no_network_is_shared_between_apps():
    # The app networks are internal, so Traefik's ports and its way out go over a network of its own. Its place on
    # each app's network comes from the rendered override.
    assert set(SERVICES["traefik"]["networks"]) == {"front", "internal"}
    assert not (COMPOSE["networks"]["front"] or {}).get("internal")
    assert SERVICES["whoami"]["networks"] == ["gate_whoami"]
    assert COMPOSE["networks"]["gate_whoami"] == {
        "name": "gate_whoami",
        "external": True,
    }
    assert set(COMPOSE["networks"]) == {"front", "internal", "gate_whoami"}


def test_the_test_page_runs_only_for_a_check():
    assert SERVICES["whoami"]["profiles"] == ["check"]
    assert [n for n, s in SERVICES.items() if "profiles" in s] == ["whoami"]


def test_valkey_and_authelia_share_a_password_from_a_file():
    valkey = SERVICES["valkey"]
    assert valkey["command"] == ["valkey-server", "/etc/valkey/valkey.conf"]
    assert "./.rendered/valkey:/etc/valkey:ro" in valkey["volumes"]
    assert valkey["secrets"] == ["valkey_password"]
    assert "valkey_password" in SERVICES["authelia"]["secrets"]
    environment = SERVICES["authelia"]["environment"]
    assert (
        environment["AUTHELIA_SESSION_REDIS_PASSWORD_FILE"]
        == "/run/secrets/valkey_password"
    )
    # valkey-cli exits 0 on an error reply, so the healthcheck looks for the answer itself.
    (_, probe) = valkey["healthcheck"]["test"]
    assert "/run/secrets/valkey_password" in probe and "grep -q PONG" in probe


def test_the_gates_scan_exceptions_are_their_own_file_and_each_says_why():
    lines = (ROOT / "gate/trivy-allowlist.txt").read_text().splitlines()
    entries = [x for x in lines if x.strip() and not x.startswith("#")]
    assert len(entries) == len({x.split()[0] for x in entries}) > 0
    for entry in entries:
        match = re.fullmatch(r"CVE-\d{4}-\d+ exp:(\S+) # \S.{20,}", entry)
        assert match, entry
        dt.date.fromisoformat(match[1])  # trivy_gate.sh judges whether it has passed
    shared = (ROOT / "scripts/release/trivy-allowlist.txt").read_text()
    assert not any(x.split()[0] in shared for x in entries), (
        "they must not cover other images"
    )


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
    (gate / ".rendered/compose.networks.yaml").write_text("c: 3\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    (bin_dir / "docker").write_text(
        f'#!/bin/sh\necho "docker $* sha=$GATE_AUTHELIA_SHA uid=$GATE_UID" >> "{log}"\n'
    )
    # FAIL_ON makes the fake fail when its arguments contain that text.
    (bin_dir / "python3").write_text(
        f'#!/bin/sh\necho "python3 $*" >> "{log}"\n'
        'case "$*" in *"${FAIL_ON:-no-such-argument}"*) exit 1 ;; esac\n'
    )
    for fake in bin_dir.iterdir():
        fake.chmod(0o755)

    def run(*args, fail_on=""):
        log.write_text("")
        done = subprocess.run(
            ["bash", str(repo / "scripts/gate.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env={
                "PATH": f"{bin_dir}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                **({"FAIL_ON": fail_on} if fail_on else {}),
            },
        )
        return done, log.read_text().splitlines()

    run.gate = gate
    return run


def test_without_a_rendered_network_list_compose_reads_the_tracked_file_only(gate_sh):
    (gate_sh.gate / ".rendered/compose.networks.yaml").unlink()
    done, calls = gate_sh("down")
    assert done.returncode == 0 and "compose.networks" not in calls[0]
    assert "-f gate/compose.yaml --profile check down" in calls[0]


def test_up_renders_first_and_marks_the_containers_with_their_configuration(gate_sh):
    done, calls = gate_sh("up")
    assert done.returncode == 0, done.stderr
    assert calls[:3] == [
        "python3 -I scripts/gate.py networks",
        "python3 -I scripts/gate_render.py",
        "python3 -I scripts/gate.py validate",
    ]
    assert calls[3].startswith(
        "docker compose -p hearth-gate --env-file gate/.env -f gate/compose.yaml "
        "-f gate/.rendered/compose.networks.yaml up -d --wait"
    )
    first = re.search(r"sha=(\w+)", calls[3]).group(1)
    (gate_sh.gate / ".rendered/authelia/configuration.yml").write_text("a: 2\n")
    changed = re.search(r"sha=(\w+)", gate_sh("up")[1][3]).group(1)
    assert changed != first, "a changed configuration recreates Authelia"


@pytest.mark.parametrize("step", ["networks", "gate_render.py", "validate"])
def test_up_starts_nothing_when_the_configuration_is_refused(gate_sh, step):
    done, calls = gate_sh("up", fail_on=step)
    assert done.returncode != 0
    assert not any(call.startswith("docker") for call in calls)


@pytest.mark.parametrize("fail_on", ["", "gate_check.py"])
def test_check_runs_the_test_page_only_while_it_checks(gate_sh, fail_on):
    done, calls = gate_sh("check", "--no-disruptive", fail_on=fail_on)
    assert (done.returncode != 0) is bool(fail_on)
    assert "--profile check up -d --wait" in calls[0]
    assert calls[0].split(" sha=")[0].endswith("whoami")
    assert calls[1] == "python3 -I scripts/gate_check.py --no-disruptive"
    assert "--profile check rm --stop --force whoami" in calls[2]


def test_down_also_removes_a_test_page_left_running(gate_sh):
    done, calls = gate_sh("down")
    assert done.returncode == 0 and "--profile check down" in calls[0]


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
    ],
)
def test_the_other_commands_go_to_their_script(gate_sh, command, script):
    done, calls = gate_sh(command)
    assert done.returncode == 0 and calls == [f"python3 -I scripts/{script}"]


def test_an_unknown_command_shows_the_help(gate_sh):
    done, calls = gate_sh("nope")
    assert done.returncode == 2 and "gate.sh init" in done.stderr and calls == []
