"""scripts/gate_check.py against a fake gate: each check fails when the gate misbehaves in its way."""

from __future__ import annotations

import importlib.util
import json
import ssl
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name: str):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


render = load("gate_render")
load("gate")
gate_check = load("gate_check")

SETTINGS = render.Settings.from_env(
    {
        "GATE_DOMAIN": "home.example.org",
        "GATE_BIND_ADDR": "198.51.100.10",
        "GATE_LAN_SUBNET": "198.51.100.0/24",
        "GATE_SUBNET": "203.0.113.0/24",
        "GATE_TRAEFIK_ADDR": "203.0.113.10",
        "GATE_REMEMBER_ME": "1y",
        "GATE_ACME_STAGING": "false",
        "GATE_ACME_EMAIL": "owner@example.org",
    }
)
ACCOUNTS = {
    name: {"password": f"pw-{name}", "email": f"{name}@example.org"}
    for name in ("t-admin", "t-kid")
}


class FakeGate:
    """A gate that behaves; each test breaks one thing through `flaws`."""

    def __init__(self, *flaws: str):
        self.flaws = set(flaws)
        self.up = True
        self.sessions_kept = True
        self.calls: list[str] = []

    # web
    def certificate_names(self, host):
        if "staging" in self.flaws:
            raise ssl.SSLCertVerificationError("untrusted")
        return ["*.home.example.org"]

    def request(self, host, path="/", method="GET", headers=None, body=None):
        headers = headers or {}
        if path == "/api/firstfactor":
            name = json.loads(body)["username"]
            return gate_check.Answer(
                200, {"set-cookie": f"authelia_session={name}; Path=/"}, "{}"
            )
        if not self.up:
            return gate_check.Answer(200 if "fail_open" in self.flaws else 500, {}, "")
        user = headers.get("Cookie", "").partition("=")[2]
        if not user or not self.sessions_kept:
            if "no_sign_in" in self.flaws:
                return gate_check.Answer(200, {}, "")
            location = "https://auth.home.example.org/?rd=x"
            return gate_check.Answer(302, {"location": location}, "")
        if user == "t-kid":
            return gate_check.Answer(200 if "kid_in" in self.flaws else 403, {}, "")
        seen = {"Remote-User": user, "Remote-Email": f"{user}@example.org"}
        if "spoofable" in self.flaws:
            seen.update({k: v for k, v in headers.items() if k.startswith("Remote")})
        lines = [f"{k}: {v}" for k, v in seen.items()]
        lines += ["Remote-Groups: Family,Admins", "X-Forwarded-For: 198.51.100.10"]
        return gate_check.Answer(200, {}, "\n".join(lines))

    # docker
    def inside(self, host, headers):
        self.calls.append("inside")
        if "open_to_containers" in self.flaws:
            return 200
        if "trusts_forwarded" in self.flaws and "X-Forwarded-For" in headers:
            return 200
        return 403

    def last_remote_ip(self):
        return "198.51.100.20" if "container_is_home" in self.flaws else "192.0.2.5"

    def stop(self):
        self.up = False

    def start(self):
        self.up = True
        self.sessions_kept = "forgets" not in self.flaws
        return True


def results(
    fake: FakeGate, accounts=ACCOUNTS, disruptive=True, tunnel=()
) -> dict[str, str]:
    checks = gate_check.Checks(SETTINGS, fake, fake, accounts, lambda: list(tunnel))
    rows = checks.run(disruptive)
    out: dict[str, str] = {}
    for row in rows:
        if row.result != "manual":
            out[row.check] = row.result
    return out


def test_a_gate_that_behaves_passes_every_check():
    got = results(FakeGate())
    assert got == {f"G-{n}": "pass" for n in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11)} | {
        "G-9": "unit"
    }


@pytest.mark.parametrize(
    ("flaw", "check"),
    [
        ("staging", "G-1"),
        ("no_sign_in", "G-2"),
        ("container_is_home", "G-3"),
        ("open_to_containers", "G-4"),
        ("trusts_forwarded", "G-5"),
        ("spoofable", "G-6"),
        ("fail_open", "G-7"),
        ("forgets", "G-10"),
        ("kid_in", "G-11"),
    ],
)
def test_each_flaw_fails_its_check(flaw, check):
    got = results(FakeGate(flaw))
    assert got[check] == "FAIL", got


def test_a_tunnel_problem_fails_g8():
    assert (
        results(FakeGate(), tunnel=["cloudflared is on homelab_gate"])["G-8"] == "FAIL"
    )


def test_without_test_accounts_the_checks_are_skipped_not_passed():
    got = results(FakeGate(), accounts={})
    assert [got[f"G-{n}"] for n in (3, 4, 5, 6, 7, 10, 11)] == ["skip"] * 7


def test_exit_status_is_never_green_after_a_skip_or_a_failure():
    row = gate_check.Row
    assert gate_check.exit_status([row("G-1", "pass", ""), row("G-9", "unit", "")]) == 0
    assert gate_check.exit_status([row("G-1", "skip", "")]) == 2
    assert gate_check.exit_status([row("G-1", "skip", ""), row("G-2", "FAIL", "")]) == 1


def test_without_restarts_authelia_is_left_alone():
    fake = FakeGate()
    got = results(fake, disruptive=False)
    assert got["G-7"] == got["G-10"] == "skip" and fake.up
