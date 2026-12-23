#!/usr/bin/env python3
"""Live checks of the running sign-in gate, G-1 to G-12, one line each (docs/GATE.md, "Check it").

    python3 -I scripts/gate_check.py [--no-disruptive]

Sends requests from this server and from a container on Docker's default network. The signed-in checks use the test
accounts of `scripts/gate.sh add-user --test`. G-7 and G-10 stop and restart Authelia for a few seconds; leave them out
with --no-disruptive. Exit status: 0 all passed, 1 a check failed, 2 nothing failed but a check could not run.
"""

from __future__ import annotations

import argparse
import http.client
import json
import logging
import re
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves it out

import gate_render as render_  # as above

import edge  # needs the line above
import gate as gate_admin  # as above

log = logging.getLogger("gate")

AUTHELIA = "hearth-gate-authelia"
TRAEFIK = "hearth-gate-traefik"
TIMEOUT_S = 15
HEALTH_WAIT_S = 90
SESSION_COOKIE = "authelia_session"


@dataclass(frozen=True)
class Answer:
    status: int
    headers: Mapping[str, str]
    body: str


@dataclass(frozen=True)
class Row:
    check: str
    result: str  # pass, FAIL, skip, or a note that does not count: unit, manual
    text: str


@dataclass(frozen=True)
class Endpoint:
    """A container's place on one Docker network."""

    container: str
    network: str
    names: frozenset[str]  # everything Docker's DNS answers with it, in lower case
    address: str


def parse_endpoints(inspected: Sequence[Mapping]) -> list[Endpoint]:
    """Every network place in the output of `docker inspect <containers>`."""
    found = []
    for container in inspected:
        name = container["Name"].lstrip("/")
        for network, at in (container["NetworkSettings"]["Networks"] or {}).items():
            names = [name, *(at.get("Aliases") or []), *(at.get("DNSNames") or [])]
            found.append(
                Endpoint(
                    name,
                    network,
                    frozenset(n.lower() for n in names),
                    at.get("IPAddress", ""),
                )
            )
    return found


def lookup_problems(
    host: str,
    network: str,
    endpoints: Sequence[Endpoint],
    joined: Sequence[str],
    answered: set[str],
) -> list[str]:
    """What is wrong with the name `host`, which Traefik looks up to reach the app on `network`.

    `joined` are Traefik's networks and `answered` what its lookup gives. Docker's DNS answers from one of those
    networks only, so a second holder of the name is refused even while the answer is right.
    """
    if network not in joined:
        return [f"Traefik is not on {network}"]
    problems, wanted = [], set()
    for e in endpoints:
        if e.network not in joined or host.lower() not in e.names:
            continue
        if (e.container, e.network) == (host, network):
            wanted.add(e.address)
        else:
            problems.append(f"{host} is also {e.container} on {e.network}")
    if answered != wanted:
        problems.append(
            f"{host} answers {', '.join(sorted(answered)) or 'nothing'}, "
            f"want {', '.join(sorted(wanted)) or 'nothing'}"
        )
    return problems


class _Connection(http.client.HTTPSConnection):
    """Connects to the gate's address while asking for, and verifying, the public name (no DNS needed)."""

    def __init__(self, address: str, host: str, context: ssl.SSLContext):
        super().__init__(host, 443, timeout=TIMEOUT_S, context=context)
        self.address = address
        self.tls = context

    def connect(self) -> None:
        raw = socket.create_connection((self.address, self.port), self.timeout)
        self.sock = self.tls.wrap_socket(raw, server_hostname=self.host)


class Http:
    """HTTPS to the gate from this server."""

    def __init__(self, address: str, staging: bool):
        self.address = address
        self.context = ssl.create_default_context()
        if staging:  # staging certificates are not trusted; G-1 reports that on its own
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE

    def certificate_names(self, host: str) -> list[str]:
        """The names of the certificate served for `host`, after full verification."""
        context = ssl.create_default_context()
        with (
            socket.create_connection((self.address, 443), TIMEOUT_S) as raw,
            context.wrap_socket(raw, server_hostname=host) as tls,
        ):
            return [
                v for k, v in tls.getpeercert().get("subjectAltName", ()) if k == "DNS"
            ]

    def request(
        self,
        host: str,
        path: str = "/",
        method: str = "GET",
        headers: Mapping[str, str] | None = None,
        body: str | None = None,
    ) -> Answer:
        connection = _Connection(self.address, host, self.context)
        try:
            connection.request(method, path, body=body, headers=dict(headers or {}))
            reply = connection.getresponse()
            found: dict[str, str] = {}
            for key, value in reply.getheaders():
                key = key.lower()
                found[key] = f"{found[key]}\n{value}" if key in found else value
            return Answer(
                reply.status, found, reply.read(65536).decode(errors="replace")
            )
        finally:
            connection.close()


class Docker:
    """The few things the checks ask of Docker. `inside` sends from a container that is on none of the gate's networks."""

    def __init__(self, address: str):
        self.address = address

    @staticmethod
    def _run(command: list[str], both: bool = False) -> str:
        done = subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=120
        )
        return done.stdout + (done.stderr if both else "")

    def inside(self, host: str, headers: Mapping[str, str]) -> int:
        """The status a container gets, or 0 when it gets no answer."""
        command = ["docker", "run", "--rm", "--network", "bridge"]
        command += ["--add-host", f"{host}:{self.address}", "--entrypoint", "wget"]
        command += [
            gate_admin.image("valkey"),
            "-S",
            "-q",
            "-O",
            "/dev/null",
            "-T",
            "10",
        ]
        command += ["--no-check-certificate"]
        for key, value in headers.items():
            command += ["--header", f"{key}: {value}"]
        out = self._run([*command, f"https://{host}/"], both=True)
        found = re.search(r"HTTP/[\d.]+ (\d{3})", out)
        return int(found.group(1)) if found else 0

    def last_remote_ip(self) -> str:
        """The client address of Authelia's latest log line that has one."""
        out = self._run(["docker", "logs", "--since", "1m", AUTHELIA], both=True)
        found = re.findall(r"remote_ip=([0-9a-fA-F.:]+)", out)
        return found[-1] if found else ""

    def networks(self, container: str) -> list[str] | None:
        out = self._run(
            ["docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", container]
        )
        return sorted(json.loads(out)) if out.strip() else None

    def endpoints(self) -> list[Endpoint]:
        """The network places of every running container."""
        ids = self._run(["docker", "ps", "-q"]).split()
        if not ids:
            return []
        return parse_endpoints(
            json.loads(self._run(["docker", "inspect", *ids]) or "[]")
        )

    def resolve(self, container: str, name: str) -> set[str]:
        """The IPv4 addresses `name` has inside a container, by that container's own DNS."""
        out = self._run(["docker", "exec", container, "nslookup", "-type=a", name])
        # The server's own "Address:" line comes before the first answer.
        _, _, answers = out.partition("Name:")
        return set(re.findall(r"^Address: ([\d.]+)$", answers, re.MULTILINE))

    def stop(self) -> None:
        self._run(["docker", "stop", AUTHELIA])

    def start(self) -> bool:
        """Start (or restart) Authelia and wait, bounded, until it is healthy."""
        self._run(["docker", "start", AUTHELIA])
        deadline = time.monotonic() + HEALTH_WAIT_S
        while time.monotonic() < deadline:
            state = self._run(
                ["docker", "inspect", "-f", "{{.State.Health.Status}}", AUTHELIA]
            )
            if state.strip() == "healthy":
                return True
            time.sleep(2)
        return False


def echo_fields(body: str) -> dict[str, str]:
    """The `Name: value` lines the whoami page answers with."""
    fields: dict[str, str] = {}
    for line in body.splitlines():
        key, sep, value = line.partition(": ")
        if sep:
            fields[key.lower()] = value.strip()
    return fields


def sign_in(web, auth_host: str, account: Mapping[str, str], name: str) -> str:
    """The session cookie, through the same call the sign-in page makes."""
    answer = web.request(
        auth_host,
        "/api/firstfactor",
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        body=json.dumps(
            {"username": name, "password": account["password"], "keepMeLoggedIn": True}
        ),
    )
    found = re.search(
        rf"{SESSION_COOKIE}=([^;\s]+)", answer.headers.get("set-cookie", "")
    )
    if answer.status != 200 or not found:
        return ""
    return f"{SESSION_COOKIE}={found.group(1)}"


class Checks:
    def __init__(
        self,
        settings: render_.Settings,
        apps: Sequence[render_.App],
        web,
        docker,
        accounts: Mapping[str, Mapping[str, str]],
        tunnel: Callable[[], Sequence[str]],
    ):
        self.settings = settings
        self.apps = apps
        self.web = web
        self.docker = docker
        self.accounts = accounts
        self.tunnel = tunnel
        self.rows: list[Row] = []
        self.whoami = settings.host("whoami")

    def add(self, check: str, ok: bool, text: str) -> None:
        self.rows.append(Row(check, "pass" if ok else "FAIL", text))

    def note(self, check: str, kind: str, text: str) -> None:
        self.rows.append(Row(check, kind, text))

    def session(self, name: str) -> str:
        account = self.accounts.get(name)
        return (
            sign_in(self.web, self.settings.host("auth"), account, name)
            if account
            else ""
        )

    def get(
        self, host: str, cookie: str = "", extra: Mapping[str, str] | None = None
    ) -> Answer:
        headers = {"Accept": "text/html", **(extra or {})}
        if cookie:
            headers["Cookie"] = cookie
        return self.web.request(host, headers=headers)

    def certificate(self) -> None:
        wildcard = f"*.{self.settings.domain}"
        try:
            names = self.web.certificate_names(self.whoami)
        except (ssl.SSLError, OSError) as err:
            staging = " (GATE_ACME_STAGING is true)" if self.settings.staging else ""
            self.add(
                "G-1", False, f"certificate not trusted{staging}: {type(err).__name__}"
            )
            return
        self.add(
            "G-1", wildcard in names, f"certificate is valid and covers {wildcard}"
        )

    def redirect(self) -> None:
        answer = self.get(self.whoami)
        portal = f"https://{self.settings.host('auth')}/"
        ok = answer.status == 302 and answer.headers.get("location", "").startswith(
            portal
        )
        self.add(
            "G-2", ok, f"no session: {answer.status} to the sign-in page (want 302)"
        )

    def signed_in(self, admin: str) -> None:
        """G-3 to G-6, with a t-admin session."""
        server = echo_fields(self.get(self.whoami, admin).body)
        status = self.docker.inside(self.whoami, {"Cookie": admin})
        remote = self.docker.last_remote_ip()
        outside = (
            not remote or render_.ipaddress.ip_address(remote) not in self.settings.lan
        )
        self.add(
            "G-3",
            bool(server.get("x-forwarded-for")) and outside,
            f"Authelia sees: this server {server.get('x-forwarded-for', 'nothing')}, "
            f"a container {remote or 'not recorded'} (must not be a home address)",
        )
        self.note(
            "G-3",
            "manual",
            "scripts/gate.sh up whoami, open it from another home device, read X-Forwarded-For",
        )
        self.add(
            "G-4",
            status == 403,
            f"a container with a valid session: {status} (want 403)",
        )
        forged = {"Cookie": admin, "X-Forwarded-For": str(self.settings.bind)}
        status = self.docker.inside(self.whoami, forged)
        self.add(
            "G-5",
            status == 403,
            f"the same with a forged X-Forwarded-For: {status} (want 403)",
        )

        spoof = {
            "Remote-User": "intruder",
            "Remote-Email": "intruder@example.org",
            "Remote-Groups": "Intruders",
            "Remote_User": "intruder",
        }
        answer = self.get(self.whoami, admin, spoof)
        seen = echo_fields(answer.body)
        ok = (
            answer.status == 200
            and seen.get("remote-user") == "t-admin"
            and seen.get("remote-email") == self.accounts["t-admin"]["email"]
            and "intruder" not in answer.body.lower()
        )
        self.add(
            "G-6",
            ok,
            f"forged identity headers are replaced; Remote-Groups is {seen.get('remote-groups')!r}",
        )

    def restarts(self, admin: str) -> None:
        """G-7 and G-10."""
        self.docker.stop()
        try:
            status = self.get(self.whoami, admin).status
        finally:
            healthy = self.docker.start()
        self.add(
            "G-7",
            status >= 500,
            f"Authelia stopped: {status} (want 5xx, never the app)",
        )
        status = self.get(self.whoami, admin).status if healthy else 0
        self.add(
            "G-10",
            status == 200,
            f"after Authelia restarted, the same session: {status}",
        )

    def isolation(self) -> None:
        problems = self.tunnel()
        self.add(
            "G-8", not problems, "; ".join(problems) or "the tunnel reaches ntfy only"
        )

    def names(self) -> None:
        """G-12: each name Traefik looks up reaches that app's container and no other."""
        joined = self.docker.networks(TRAEFIK)
        if joined is None:
            self.note("G-12", "skip", f"{TRAEFIK} is not running")
            return
        endpoints = self.docker.endpoints()
        problems, absent = [], []
        # The forward-auth address: also proves that Docker listed the containers at all.
        address = str(self.settings.authelia_address)
        holders = [
            e.container
            for e in endpoints
            if (e.network, e.address) == (render_.INTERNAL_NETWORK, address)
        ]
        if holders != [AUTHELIA]:
            problems.append(
                f"{address}, which Traefik asks to sign people in, is "
                f"{', '.join(holders) or 'nobody'}, want {AUTHELIA}"
            )
        for app in self.apps:
            host = app.upstream.removeprefix("http://").rpartition(":")[0]
            answered = self.docker.resolve(TRAEFIK, host)
            found = lookup_problems(host, app.network, endpoints, joined, answered)
            problems += found
            if not found and not answered:
                absent.append(host)
        reached = f"{len(self.apps) - len(absent)} app names reach their own container"
        if absent:
            reached += f"; not running: {', '.join(absent)}"
        self.add("G-12", not problems, "; ".join(problems) or reached)

    def kid(self) -> None:
        cookie = self.session("t-kid")
        if not cookie:
            self.note(
                "G-11", "skip", "no t-kid sign-in: scripts/gate.sh add-user --test"
            )
            return
        statuses = [
            self.get(self.settings.host(n), cookie).status for n in ("whoami", "suite")
        ]
        self.add(
            "G-11",
            statuses == [403, 403],
            f"a child at the test page and suite: {statuses}",
        )

    def run(self, disruptive: bool) -> list[Row]:
        self.certificate()
        self.redirect()
        admin = self.session("t-admin")
        if admin:
            self.signed_in(admin)
        else:
            for check in ("G-3", "G-4", "G-5", "G-6"):
                self.note(
                    check, "skip", "no t-admin sign-in: scripts/gate.sh add-user --test"
                )
        if admin and disruptive:
            self.restarts(admin)
        else:
            for check in ("G-7", "G-10"):
                self.note(check, "skip", "needs a t-admin sign-in and restarts allowed")
        self.isolation()
        self.note(
            "G-9", "unit", "refusals are tested by tests/gate/test_gate_render.py"
        )
        self.kid()
        self.names()
        return self.rows


def exit_status(rows: Sequence[Row]) -> int:
    results = {row.result for row in rows}
    return 1 if "FAIL" in results else 2 if "skip" in results else 0


def tunnel_problems() -> list[str]:
    """G-8: cloudflared stays off the gate's networks and routes ntfy only (see scripts/edge.py)."""
    env = edge.read_env(edge.ENV_FILE)
    row = edge.tunnel_row(env) if env else None
    return [] if row is None or row[0] != "FAIL" else [row[1]]


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="gate: %(message)s")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--no-disruptive", action="store_true", help="leave Authelia running"
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        settings = render_.Settings.from_env(edge.read_env(render_.GATE_DIR / ".env"))
        saved = gate_admin.ROOT / ".claude/work/gate-test-accounts.json"
        accounts = (
            json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {}
        )
        checks = Checks(
            settings,
            render_.load_apps(render_.GATE_DIR),
            Http(str(settings.bind), settings.staging),
            Docker(str(settings.bind)),
            accounts,
            tunnel_problems,
        )
        rows = checks.run(not args.no_disruptive)
    except (
        render_.RenderError,
        OSError,
        subprocess.TimeoutExpired,
        yaml.YAMLError,
    ) as err:
        log.error("%s", err)
        return 1
    for row in rows:
        print(f"{row.result:<6} {row.check:<5} {row.text}")
    return exit_status(rows)


if __name__ == "__main__":
    sys.exit(main())
