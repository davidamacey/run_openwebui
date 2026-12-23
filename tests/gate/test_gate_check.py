"""scripts/gate_check.py against a fake gate: each check fails when the gate misbehaves in its way."""

from __future__ import annotations

import importlib.util
import json
import ssl
import sys
from pathlib import Path

import pytest
import yaml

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
        "GATE_REMEMBER_ME": "1y",
        "GATE_ACME_STAGING": "false",
        "GATE_ACME_EMAIL": "owner@example.org",
    }
)
APPS = render.parse_apps(yaml.safe_load((ROOT / "gate/apps.example.yaml").read_text()))
TRAEFIK_NETWORKS = sorted(
    [a.network for a in APPS] + ["hearth-gate_front", "hearth-gate_internal"]
)
AUTHELIA_IP = str(SETTINGS.authelia_address)
ACCOUNTS = {
    name: {"password": f"pw-{name}", "email": f"{name}@example.org"}
    for name in ("t-admin", "t-kid")
}


def host_of(app) -> str:
    return app.upstream.removeprefix("http://").rpartition(":")[0]


def inspected(name: str, **networks: tuple) -> dict:
    """One container of `docker inspect`: each network with (address, aliases, DNS names)."""
    return {
        "Name": f"/{name}",
        "NetworkSettings": {
            "Networks": {
                network: {
                    "IPAddress": address,
                    "Aliases": aliases or None,
                    "DNSNames": [name, *aliases, *dns],
                }
                for network, (address, aliases, dns) in networks.items()
            }
        },
    }


def running() -> tuple[list[dict], dict[str, set[str]]]:
    """Every app and the gate itself, as `docker inspect` shows them, and what Traefik's lookups answer."""
    containers = [
        inspected(
            "hearth-gate-authelia",
            **{"hearth-gate_internal": (AUTHELIA_IP, ["authelia"], ["0123456789ab"])},
        )
    ]
    answers = {}
    for n, app in enumerate(APPS):
        address = f"203.0.113.{n + 2}"
        containers.append(
            inspected(host_of(app), **{app.network: (address, ["web"], [])})
        )
        answers[host_of(app)] = {address}
    return containers, answers


class FakeGate:
    """A gate that behaves; each test breaks one thing through `flaws`."""

    def __init__(self, *flaws: str):
        self.flaws = set(flaws)
        self.up = True
        self.sessions_kept = True
        self.calls: list[str] = []
        self.containers, self.answers = running()
        self.traefik: list[str] | None = list(TRAEFIK_NETWORKS)

    # names
    def networks(self, container):
        return self.traefik

    def endpoints(self):
        return gate_check.parse_endpoints(self.containers)

    def resolve(self, container, name):
        assert container == "hearth-gate-traefik"
        return self.answers.get(name, set())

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
    checks = gate_check.Checks(
        SETTINGS, APPS, fake, fake, accounts, lambda: list(tunnel)
    )
    rows = checks.run(disruptive)
    out: dict[str, str] = {}
    for row in rows:
        if row.result != "manual":
            out[row.check] = row.result
    return out


def test_a_gate_that_behaves_passes_every_check():
    got = results(FakeGate())
    assert got == {f"G-{n}": "pass" for n in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12)} | {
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
        results(FakeGate(), tunnel=["cloudflared is on gate_hearth"])["G-8"] == "FAIL"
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


# --- G-12: the names Traefik looks up ----------------------------------------------------------------------------


def names(fake: FakeGate):
    checks = gate_check.Checks(SETTINGS, APPS, fake, fake, {}, list)
    checks.names()
    (row,) = checks.rows
    assert row.check == "G-12"
    return row


def test_an_app_that_takes_another_apps_name_is_caught_even_while_dns_is_right():
    fake = FakeGate()
    # On another app's network, under the name Traefik looks up for Hearth. Docker answers from one network only,
    # so the lookup can still look right today.
    fake.containers.append(
        inspected("intruder", gate_ring=("203.0.113.200", ["Hearth-WebUI"], []))
    )
    row = names(fake)
    assert row.result == "FAIL"
    assert "hearth-webui" in row.text and "intruder on gate_ring" in row.text


def test_a_name_known_to_dns_only_is_caught_too():
    fake = FakeGate()
    fake.containers.append(
        inspected("intruder", gate_ring=("203.0.113.200", [], ["hearth-webui"]))
    )
    assert names(fake).result == "FAIL"


def test_a_lookup_that_answers_another_address_fails():
    fake = FakeGate()
    fake.answers["hearth-webui"] = {"203.0.113.200"}
    row = names(fake)
    assert row.result == "FAIL" and "203.0.113.200" in row.text


def test_a_name_on_a_network_traefik_is_not_on_is_nobodys_business():
    fake = FakeGate()
    fake.containers.append(
        inspected("intruder", other_default=("203.0.113.200", ["hearth-webui"], []))
    )
    assert names(fake).result == "pass"


def without(fake: FakeGate, host: str) -> FakeGate:
    fake.containers = [c for c in fake.containers if c["Name"] != f"/{host}"]
    fake.answers.pop(host, None)
    return fake


def test_an_app_that_is_not_running_passes_and_is_listed():
    row = names(without(FakeGate(), "hearth-webui"))
    assert row.result == "pass" and "not running: hearth-webui" in row.text


def test_a_stopped_apps_name_that_still_answers_fails():
    # For example from the network's own DNS, by way of a search domain.
    fake = without(FakeGate(), "hearth-webui")
    fake.answers["hearth-webui"] = {"192.0.2.77"}
    assert names(fake).result == "FAIL"


def test_the_right_container_on_the_wrong_network_fails():
    fake = without(FakeGate(), "hearth-webui")
    fake.containers.append(
        inspected("hearth-webui", gate_ring=("203.0.113.200", [], []))
    )
    fake.answers["hearth-webui"] = {"203.0.113.200"}
    assert names(fake).result == "FAIL"


def test_traefik_off_an_apps_network_fails():
    fake = FakeGate()
    fake.traefik.remove("gate_hearth")
    row = names(fake)
    assert row.result == "FAIL" and "not on gate_hearth" in row.text


@pytest.mark.parametrize("holder", [None, "intruder"])
def test_authelia_must_hold_the_address_traefik_asks(holder):
    fake = without(FakeGate(), "hearth-gate-authelia")
    if holder:
        fake.containers.append(
            inspected(holder, **{"hearth-gate_internal": (AUTHELIA_IP, [], [])})
        )
    row = names(fake)
    assert row.result == "FAIL" and AUTHELIA_IP in row.text


def test_no_answer_from_docker_is_not_a_pass():
    fake = FakeGate()
    fake.containers, fake.answers = [], {}
    assert names(fake).result == "FAIL"


def test_without_traefik_the_names_are_not_checked():
    fake = FakeGate()
    fake.traefik = None
    assert names(fake).result == "skip"


NSLOOKUP = """Server:\t\t127.0.0.11
Address:\t127.0.0.11:53

Non-authoritative answer:
Name:\thearth-webui
Address: 203.0.113.2
Name:\thearth-webui
Address: 203.0.113.3

"""
NOT_FOUND = """Server:\t\t127.0.0.11
Address:\t127.0.0.11:53

** server can't find no-such-name: NXDOMAIN

"""


@pytest.mark.parametrize(
    ("output", "found"),
    [(NSLOOKUP, {"203.0.113.2", "203.0.113.3"}), (NOT_FOUND, set()), ("", set())],
)
def test_the_lookup_is_made_inside_traefik_and_read(monkeypatch, output, found):
    calls = []

    def run(command, both=False):
        calls.append(command)
        return output

    monkeypatch.setattr(gate_check.Docker, "_run", staticmethod(run))
    docker = gate_check.Docker("198.51.100.10")
    assert docker.resolve("hearth-gate-traefik", "hearth-webui") == found
    assert calls == [
        ["docker", "exec", "hearth-gate-traefik", "nslookup", "-type=a", "hearth-webui"]
    ]


def test_every_running_container_is_inspected(monkeypatch):
    containers = [inspected("a", gate_hearth=("203.0.113.2", ["web"], []))]

    def run(command, both=False):
        if command[:2] == ["docker", "ps"]:
            return "abc\ndef\n"
        assert command == ["docker", "inspect", "abc", "def"]
        return json.dumps(containers)

    monkeypatch.setattr(gate_check.Docker, "_run", staticmethod(run))
    (endpoint,) = gate_check.Docker("198.51.100.10").endpoints()
    assert (endpoint.container, endpoint.network) == ("a", "gate_hearth")
    assert endpoint.address == "203.0.113.2"
    assert endpoint.names == {"a", "web"}
