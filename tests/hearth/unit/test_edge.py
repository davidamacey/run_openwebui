"""The shared ntfy and tunnel (edge/compose.yaml, scripts/edge.py, scripts/edge.sh) and Hearth's use of it."""

from __future__ import annotations

import importlib.util
import json
import logging
import math
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = yaml.safe_load((ROOT / "edge/compose.yaml").read_text())
NTFY = COMPOSE["services"]["ntfy"]
TUNNEL = COMPOSE["services"]["cloudflared"]

_spec = importlib.util.spec_from_file_location("edge", ROOT / "scripts/edge.py")
edge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(edge)

PHONE_PW = "correct horse battery"


# --- compose -----------------------------------------------------------------------------------------------------


def test_images_are_pinned_by_tag_and_digest():
    for service in (NTFY, TUNNEL):
        image = service["image"]
        assert re.search(r":[\w.]+@sha256:[0-9a-f]{64}$", image), image
        assert ":latest" not in image


def test_ntfy_denies_everyone_by_default_and_declares_its_accounts():
    env = NTFY["environment"]
    assert env["NTFY_AUTH_DEFAULT_ACCESS"] == "deny-all"
    assert env["NTFY_AUTH_FILE"].startswith("/var/lib/ntfy/")
    for key in (
        "NTFY_AUTH_USERS",
        "NTFY_AUTH_ACCESS",
        "NTFY_AUTH_TOKENS",
        "NTFY_BASE_URL",
    ):
        assert env[key].startswith(f"${{{key}:?"), key
    assert env["NTFY_ENABLE_SIGNUP"] == "false" and env["NTFY_ENABLE_LOGIN"] == "false"
    assert env["NTFY_WEB_ROOT"] == "disable"


def test_ntfy_wakes_iphones_through_ntfy_sh_and_trusts_cloudflares_header():
    env = NTFY["environment"]
    assert env["NTFY_UPSTREAM_BASE_URL"] == "https://ntfy.sh"
    assert env["NTFY_BEHIND_PROXY"] == "true"
    assert env["NTFY_PROXY_FORWARDED_HEADER"] == "CF-Connecting-IP"


def test_pictures_live_as_long_as_the_cache():
    env = NTFY["environment"]
    hours = {
        k: int(env[k].removesuffix("h"))
        for k in ("NTFY_CACHE_DURATION", "NTFY_ATTACHMENT_EXPIRY_DURATION")
    }
    assert hours["NTFY_CACHE_DURATION"] >= hours["NTFY_ATTACHMENT_EXPIRY_DURATION"]


def test_ntfy_is_published_on_loopback_only_and_the_tunnel_not_at_all():
    assert NTFY["ports"] == ["127.0.0.1:${EDGE_NTFY_PORT:-9570}:80"]
    assert "ports" not in TUNNEL
    for service in (NTFY, TUNNEL):
        assert "network_mode" not in service
        assert service["cap_drop"] == ["ALL"]
        assert service["security_opt"] == ["no-new-privileges:true"]


def test_the_tunnel_reads_its_token_from_a_file_and_reaches_only_the_edge_network():
    command = TUNNEL["command"]
    assert "--token-file" in command and "--token" not in command
    assert "TUNNEL_TOKEN" not in yaml.safe_dump(TUNNEL)
    assert TUNNEL["secrets"] == ["tunnel_token"]
    assert COMPOSE["secrets"]["tunnel_token"]["file"] == "./tunnel_token"
    assert TUNNEL["networks"] == ["edge"]
    assert set(NTFY["networks"]) == {"ntfy", "edge"}
    assert all(n["aliases"] == ["homelab-ntfy"] for n in NTFY["networks"].values())
    assert COMPOSE["networks"] == {
        "ntfy": {"name": "homelab_ntfy"},
        "edge": {"name": "homelab_edge"},
    }


def test_secrets_are_ignored_by_git():
    paths = ["edge/.env", "edge/tunnel_token", "edge/.env.pre-edge"]
    done = subprocess.run(
        ["git", "check-ignore", *paths],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.split() == paths


def test_the_example_has_placeholders_only():
    text = (ROOT / "edge/.env.example").read_text()
    assert "example.org" in text
    assert not re.search(r"tk_[a-z0-9]{29}", text) and not re.search(
        r"\$2[aby]\$", text
    )


# --- edge.py ----------------------------------------------------------------------------------------------------


class Fakes:
    def __init__(self):
        self.count = 0

    def hasher(self, password: str) -> str:
        return f"$2a$10${len(password):053d}"

    def token(self) -> str:
        self.count += 1
        return f"tk_{self.count:029d}"


@pytest.fixture
def tool(tmp_path):
    fakes = Fakes()
    env_file = tmp_path / "edge/.env"
    return edge.Edge(env_file, fakes.hasher, fakes.token, lambda: PHONE_PW), env_file


def test_init_makes_a_read_only_phone_and_one_write_only_publisher_per_app(tool):
    made, env_file = tool
    made.init("Example.org", ["ring", "hearth", "host"], {})
    env = edge.read_env(env_file)
    prefix = env["EDGE_TOPIC_PREFIX"]
    assert re.fullmatch(r"[0-9a-f]{8}", prefix)
    assert env["NTFY_BASE_URL"] == "https://ntfy.example.org"
    assert env["NTFY_AUTH_ACCESS"].split(",") == [
        f"phone:{prefix}-*:read-only",
        f"pub-ring:{prefix}-ring*:write-only",
        f"pub-hearth:{prefix}-hearth*:write-only",
        f"pub-host:{prefix}-host*:write-only",
    ]
    users = env["NTFY_AUTH_USERS"].split(",")
    assert [u.split(":")[0] for u in users] == [
        "phone",
        "pub-ring",
        "pub-hearth",
        "pub-host",
    ]
    assert all(u.endswith(":user") for u in users)
    tokens = env["NTFY_AUTH_TOKENS"].split(",")
    assert [t.split(":")[2] for t in tokens] == ["ring", "hearth", "host"]
    assert len({t.split(":")[1] for t in tokens}) == 3
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    raw = env_file.read_text()
    assert "NTFY_AUTH_USERS='" in raw and "NTFY_AUTH_TOKENS='" in raw


def test_init_refuses_to_run_twice(tool):
    made, _ = tool
    made.init("example.org", ["ring"], {})
    with pytest.raises(edge.EdgeError, match="already"):
        made.init("example.org", ["ring"], {})


@pytest.mark.parametrize(
    "domain", ["", "localhost", "ntfy example.org", "http://example.org", "203.0.113.7"]
)
def test_init_wants_a_domain_name(tool, domain):
    made, _ = tool
    with pytest.raises(edge.EdgeError, match="domain"):
        made.init(domain, ["ring"], {})


@pytest.mark.parametrize("app", ["phone", "Ring", "r", "ring-cam", "a" * 17])
def test_app_names_are_short_lower_case_words(tool, app):
    made, _ = tool
    with pytest.raises(edge.EdgeError, match="app name"):
        made.init("example.org", [app], {})


def test_app_env_files_get_their_url_and_token_and_keep_a_copy_of_old_values(
    tool, tmp_path
):
    made, _ = tool
    ring, hearth = tmp_path / "ring.env", tmp_path / "hearth.env"
    ring.write_text("NTFY_TOPIC=old\nNTFY_PUBLISH_URL=https://ntfy.sh/old\nOTHER=1\n")
    hearth.write_text("HEARTH_API_KEY=k\n")
    made.init("example.org", ["ring", "hearth"], {"ring": ring, "hearth": hearth})
    env = edge.read_env(made.env_file)
    prefix, tokens = env["EDGE_TOPIC_PREFIX"], edge.Accounts(env)
    ring_env = edge.read_env(ring)
    assert ring_env["NTFY_PUBLISH_URL"] == f"http://homelab-ntfy/{prefix}-ring"
    assert ring_env["NTFY_TOKEN"] == tokens.token_of("ring")
    assert ring_env["NTFY_BASE_URL"] == "https://ntfy.example.org"
    assert ring_env["OTHER"] == "1" and ring_env["NTFY_TOPIC"] == "old"
    backup = ring.with_name("ring.env.pre-edge")
    assert "NTFY_PUBLISH_URL=https://ntfy.sh/old" in backup.read_text()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    hearth_env = edge.read_env(hearth)
    assert hearth_env["HEARTH_NTFY_URL"] == f"http://homelab-ntfy/{prefix}-hearth"
    assert hearth_env["HEARTH_NTFY_TOKEN"] == tokens.token_of("hearth")
    assert "NTFY_BASE_URL" not in hearth_env
    assert not hearth.with_name("hearth.env.pre-edge").exists()


def test_add_app_and_rotate_change_only_what_they_name(tool):
    made, env_file = tool
    made.init("example.org", ["ring", "hearth"], {})
    before = edge.Accounts(edge.read_env(env_file))
    made.add_app("garage", {})
    after = edge.Accounts(edge.read_env(env_file))
    assert after.apps() == ["ring", "hearth", "garage"]
    assert after.token_of("ring") == before.token_of("ring")
    made.rotate("ring", {})
    rotated = edge.Accounts(edge.read_env(env_file))
    assert rotated.token_of("ring") != before.token_of("ring")
    assert rotated.token_of("hearth") == before.token_of("hearth")
    assert rotated.users == after.users
    with pytest.raises(edge.EdgeError, match="exists"):
        made.add_app("ring", {})
    with pytest.raises(edge.EdgeError, match="no app"):
        made.rotate("nope", {})


def test_nothing_secret_is_logged(tool, tmp_path, caplog):
    made, env_file = tool
    caplog.set_level(logging.INFO)
    made.init("example.org", ["ring", "hearth"], {"hearth": tmp_path / "h.env"})
    env = edge.read_env(env_file)
    assert caplog.text, "the tool reports what it wrote"
    for secret in (
        env["NTFY_AUTH_TOKENS"],
        PHONE_PW,
        *re.findall(r"\$2a\$[^:]+", env["NTFY_AUTH_USERS"]),
    ):
        for part in secret.split(","):
            assert part.split(":")[-2 if part.count(":") > 1 else 0] not in caplog.text


def test_check_reports_a_rule_that_does_not_hold(tool, monkeypatch, capsys):
    made, env_file = tool
    made.init("example.org", ["ring", "hearth"], {})
    env = edge.read_env(env_file)

    def fake_publish(base, topic, token, text, headers):
        if token is None:
            return 200  # anonymous publishing wrongly allowed
        return 200 if topic.endswith(_app_of(env, token)) else 403

    monkeypatch.setattr(edge, "publish", fake_publish)
    monkeypatch.setattr(edge, "read_poll", lambda base, topic, token: 403)
    assert edge.check(env, to_phone=False) is False
    out = capsys.readouterr().out
    assert "FAIL  anonymous publish: 200 (want 403)" in out
    assert "pass  ring publishes to its topic" in out
    assert "pass  ring publishes to hearth's topic: 403" in out


def _app_of(env, token):
    accounts = edge.Accounts(env)
    return next(app for app in accounts.apps() if accounts.token_of(app) == token)


# --- edge.sh and hearth.sh --------------------------------------------------------------------------------------


@pytest.fixture
def edge_sh(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/edge.sh", repo / "scripts")
    shutil.copytree(
        ROOT / "edge",
        repo / "edge",
        ignore=shutil.ignore_patterns(".env", "tunnel_token"),
    )
    env_file = repo / "edge/.env"
    env_file.write_text("NTFY_BASE_URL=https://ntfy.example.org\n")
    env_file.chmod(0o600)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    (bin_dir / "docker").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\n')
    (bin_dir / "docker").chmod(0o755)

    def run(*args):
        log.write_text("")
        done = subprocess.run(
            ["bash", str(repo / "scripts/edge.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)},
        )
        return done, log.read_text().splitlines()

    run.repo = repo
    return run


def test_up_without_a_tunnel_token_starts_ntfy_only(edge_sh):
    done, calls = edge_sh("up")
    assert done.returncode == 0, done.stderr
    (up,) = calls
    assert up.startswith(
        "compose -p hearth-edge --env-file edge/.env -f edge/compose.yaml up -d --wait"
    )
    assert up.endswith(" ntfy")
    assert "only ntfy starts" in done.stdout


def test_up_with_a_tunnel_token_starts_both(edge_sh):
    (edge_sh.repo / "edge/tunnel_token").write_text("t")
    done, calls = edge_sh("up")
    assert done.returncode == 0, done.stderr
    assert calls[0].endswith(" ntfy cloudflared")


def test_up_refuses_an_env_file_others_can_read(edge_sh):
    (edge_sh.repo / "edge/.env").chmod(0o644)
    done, calls = edge_sh("up")
    assert done.returncode != 0 and "mode 600" in done.stderr
    assert calls == []


def test_the_tunnel_alone_needs_its_token(edge_sh):
    done, calls = edge_sh("up", "cloudflared")
    assert done.returncode != 0 and "tunnel_token" in done.stderr
    assert calls == []


def test_hearth_adds_the_ntfy_overlay_only_for_the_shared_ntfy(hearth):
    for url, expected in (
        ("http://homelab-ntfy/abcd1234-hearth", True),
        ("http://ntfy/hearth-status", False),
    ):
        done, calls = hearth("up", extra=(f"HEARTH_NTFY_URL={url}",))
        assert done.returncode == 0, done.stderr
        up = [c for c in calls if " up " in c][
            -1
        ]  # the fixture's log keeps earlier runs
        assert ("-f compose/hearth-ntfy.yaml" in up) is expected


def test_the_overlay_puts_the_gateway_on_both_networks():
    overlay = yaml.safe_load((ROOT / "compose/hearth-ntfy.yaml").read_text())
    assert overlay["services"]["hearth-gateway"]["networks"] == [
        "oi_net",
        "homelab_ntfy",
    ]
    assert overlay["networks"]["homelab_ntfy"] == {"external": True}


def test_the_generated_phone_password_is_easy_to_type_and_strong(tmp_path):
    path = tmp_path / "phone_password"
    first = edge.generated_phone_password(path)
    assert re.fullmatch(r"([a-z2-9]{4}-){4}[a-z2-9]{4}", first)
    assert not set(first) & set("01ilo")
    assert 20 * math.log2(len(edge.READABLE)) > 95
    assert not path.exists()
    edge.save_phone_password(path, first)
    assert path.read_text() == first + "\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(edge.EdgeError):
        edge.generated_phone_password(path)
    assert edge.generated_phone_password(path, replace=True) != first


def test_a_rotation_that_fails_at_hashing_leaves_the_password_file_alone(
    tmp_path, monkeypatch
):
    path = tmp_path / "phone_password"
    path.write_text("working-password\n")
    env_file = tmp_path / ".env"
    env_file.write_text(
        "NTFY_AUTH_USERS=''\nNTFY_AUTH_ACCESS=''\nNTFY_AUTH_TOKENS=''\n"
    )

    def broken_hasher(_password):
        raise subprocess.TimeoutExpired("docker", 30)

    real = edge.Edge
    monkeypatch.setattr(edge, "PHONE_PASSWORD_FILE", path)
    monkeypatch.setattr(
        edge, "Edge", lambda: real(env_file=env_file, hasher=broken_hasher)
    )
    assert edge.main(["rotate", "phone", "--generate-phone-password"]) == 1
    assert path.read_text() == "working-password\n"


# --- the tunnel and the sign-in gate -------------------------------------------------------------------------------

ROUTES = [
    {"hostname": "ntfy.example.org", "path": None, "service": "http://homelab-ntfy:80"},
    {"hostname": "", "path": None, "service": "http_status:404"},
]


def tunnel(ingress=ROUTES, networks=("homelab_edge",)):
    """`docker` as edge.tunnel_row uses it."""

    def run(command):
        if command[1] == "inspect":
            return "" if networks is None else json.dumps({n: {} for n in networks})
        return json.dumps({"version": 1, "config": {"ingress": ingress}})

    return edge.tunnel_row({"NTFY_BASE_URL": "https://ntfy.example.org"}, run)


def test_the_tunnel_passes_with_the_ntfy_route_and_the_catch_all_only():
    assert tunnel()[0] == "pass"


@pytest.mark.parametrize(
    "ingress",
    [
        [
            {"hostname": "hearth.example.org", "service": "http://hearth-webui:8080"},
            *ROUTES,
        ],
        [ROUTES[0], {"hostname": "", "service": "https://hearth-gate-traefik:443"}],
        [{**ROUTES[0], "service": "https://hearth-gate-traefik:443"}, ROUTES[1]],
        [{**ROUTES[0], "hostname": "*.example.org"}, ROUTES[1]],
        [],
    ],
)
def test_any_other_tunnel_route_fails(ingress):
    assert tunnel(ingress)[0] == "FAIL"


@pytest.mark.parametrize(
    "network", ["gate_hearth", "gate_opensuite", "hearth-gate_front"]
)
def test_cloudflared_on_any_network_of_the_gate_fails(network):
    result, text = tunnel(networks=("homelab_edge", network))
    assert result == "FAIL" and network in text


def test_a_tunnel_that_is_not_running_is_not_reported_as_passing():
    assert tunnel(networks=None)[0] == "skip"


def test_check_adds_the_tunnel_line_and_fails_with_it(tool, monkeypatch, capsys):
    made, env_file = tool
    made.init("example.org", ["ring"], {})
    env = edge.read_env(env_file)
    monkeypatch.setattr(
        edge, "publish", lambda b, t, token, x, h: 403 if token is None else 200
    )
    monkeypatch.setattr(edge, "read_poll", lambda base, topic, token: 403)
    assert edge.check(env, False, lambda _env: ("pass", "tunnel: ntfy only")) is True
    assert edge.check(env, False, lambda _env: ("FAIL", "tunnel: too much")) is False
    assert "FAIL  tunnel: too much" in capsys.readouterr().out
