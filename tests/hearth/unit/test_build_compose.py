"""compose/hearth-build.yaml and hearth/build: what the sandbox may touch. Static checks; the live wave probes it."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = yaml.safe_load((ROOT / "compose/hearth-build.yaml").read_text())
SERVICES = COMPOSE["services"]
SANDBOX = SERVICES["hearth-build"]
EGRESS = SERVICES["hearth-build-egress"]
OURS = [SANDBOX, EGRESS]
DOCKERFILE = (ROOT / "hearth/build/Dockerfile").read_text()


@pytest.mark.parametrize("service", OURS, ids=["sandbox", "egress"])
def test_no_way_to_the_host(service):
    for key in ("privileged", "devices", "runtime", "cap_add", "pid", "ipc"):
        assert key not in service, key
    assert "network_mode" not in service
    assert "ports" not in service
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["pids_limit"] > 0 and service["mem_limit"]
    text = yaml.safe_dump(service)
    for forbidden in ("docker.sock", "/mnt/nas", "gpu", "nvidia", "env_file"):
        assert forbidden not in text, forbidden
    assert not any(".env" in str(v) for v in service["volumes"])


def test_the_sandbox_mounts_its_home_the_projects_and_the_config_only():
    mounts = {
        v.split(":")[1] if isinstance(v, str) else v["target"]: v
        for v in SANDBOX["volumes"]
    }
    assert set(mounts) == {"/home/user", "/home/user/projects", "/etc/opencode"}
    assert mounts["/home/user"] == "hearth_build_home:/home/user"
    projects = mounts["/home/user/projects"]
    assert projects["source"] == (
        "${HEARTH_BUILD_PROJECTS:-/mnt/nvm/repos/hearth-projects}"
    )
    assert projects["bind"] == {"create_host_path": False}
    assert mounts["/etc/opencode"]["read_only"] is True
    assert mounts["/etc/opencode"]["source"] == "./hearth/generated/opencode"


def test_the_only_secret_in_the_sandbox_is_the_machines_own_key():
    env = SANDBOX["environment"]
    assert env["OPEN_TERMINAL_API_KEY"].startswith("${HEARTH_BUILD_KEY:?")
    referenced = set(re.findall(r"\$\{(\w+)", yaml.safe_dump(COMPOSE)))
    assert referenced == {
        "HEARTH_BUILD_KEY",
        "HEARTH_BUILD_MAX_S",
        "HEARTH_BUILD_PROJECTS",
    }


def test_the_sandbox_runs_opencode_only_through_the_limited_command():
    env = SANDBOX["environment"]
    assert env["OPEN_TERMINAL_AGENTS"] == "opencode"
    assert env["OPEN_TERMINAL_OPENCODE_COMMAND"] == "/usr/local/bin/hearth-opencode-acp"


def test_the_sandbox_is_on_the_internal_network_alone_and_leaves_through_the_proxy():
    assert SANDBOX["networks"] == ["hearth_build"]
    net = COMPOSE["networks"]["hearth_build"]
    assert net["internal"] is True
    # without this the host answers on the bridge address of an internal network
    assert net["driver_opts"] == {
        "com.docker.network.bridge.gateway_mode_ipv4": "isolated"
    }
    assert set(EGRESS["networks"]) == {"hearth_build", "hearth_build_egress"}
    env = SANDBOX["environment"]
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        assert env[name] == "http://hearth-build-egress:3128"
    for name in ("NO_PROXY", "no_proxy"):
        assert {"glimmer", "open-webui", "localhost"} <= set(env[name].split(","))


def test_only_glimmer_and_open_webui_join_the_sandbox_network():
    assert set(SERVICES) == {
        "hearth-build",
        "hearth-build-egress",
        "open-webui",
        "vllm-glimmer-gptq",
    }
    assert set(SERVICES["open-webui"]["networks"]) == {"oi_net", "hearth_build"}
    glimmer = SERVICES["vllm-glimmer-gptq"]["networks"]
    assert set(glimmer) == {"oi_net", "hearth_build"}
    assert glimmer["hearth_build"] == {"aliases": ["glimmer"]}


def test_the_proxy_runs_unprivileged_with_our_rules():
    assert EGRESS["user"] == "13:13"
    assert EGRESS["read_only"] is True
    assert "./hearth/build/squid.conf:/etc/squid/squid.conf:ro" in EGRESS["volumes"]


def test_every_image_is_pinned_by_digest():
    froms = re.findall(r"^FROM (\S+)", DOCKERFILE, flags=re.MULTILINE)
    assert len(froms) == 2
    for image in [*froms, EGRESS["image"]]:
        assert re.search(r"@sha256:[0-9a-f]{64}$", image), image


def test_the_image_takes_away_sudo_and_the_file_capability_and_ends_unprivileged():
    assert "setcap -r /usr/local/bin/python3-ot" in DOCKERFILE
    assert "NOPASSWD" in DOCKERFILE and "/etc/sudoers" in DOCKERFILE
    assert re.findall(r"^USER (\S+)", DOCKERFILE, flags=re.MULTILINE)[-1] == "user"
    assert "OPENCODE_VERSION=2.6.6" in DOCKERFILE
    assert "gitleaks dir /std" in DOCKERFILE


def test_git_in_the_sandbox_has_an_identity_and_no_push(tmp_path):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_SYSTEM": str(ROOT / "hearth/build/gitconfig"),
    }

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        ).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "chore: x")
    assert git("log", "--format=%an") == "Hearth Build"
    for i, url in enumerate(
        [
            "https://example.org/a.git",
            "ssh://example.org/a",
            "git@example.org:a.git",
        ]  # public-scan: ok (example host)
    ):
        git("remote", "add", f"r{i}", url)
        assert git("remote", "get-url", "--push", f"r{i}").startswith("no-push://")
        assert git("remote", "get-url", f"r{i}") == url  # fetching still works
