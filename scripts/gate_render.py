#!/usr/bin/env python3
"""Render the sign-in gate's Traefik and Authelia configuration (gate/, docs/GATE.md).

    python3 -I scripts/gate_render.py [--gate-dir gate]

Reads gate/.env, gate/apps.yaml and the gate secrets and writes gate/.rendered/ (git-ignored, mode 600: the routes hold
the per-app secrets): the Traefik, Authelia and Valkey configuration, and the compose file that puts Traefik on each
app's network. It refuses, and writes nothing, when an input would weaken the gate. Nothing secret is printed.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import re
import stat
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from string import Template

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves it out

from edge import (  # needs the line above
    APP_NETWORK_PREFIX,
    DOMAIN,
    read_env,
    write_private,
)

log = logging.getLogger("gate")

ROOT = Path(__file__).resolve().parent.parent
GATE_DIR = ROOT / "gate"
# Traefik asks Authelia by a fixed address, never by name: it is on every app's network, and Docker answers a name with
# whichever of those networks has it first, container names and aliases alike
# (https://docs.docker.com/reference/compose-file/services/#aliases).
AUTHELIA_PORT = 9091
# `internal` as compose names it, and its range unless gate/.env sets GATE_INTERNAL_SUBNET.
INTERNAL_NETWORK = "hearth-gate_internal"
INTERNAL_SUBNET = (
    "10.213.77.0/28"  # public-scan: ok (a Docker network no one else reaches)
)
INTERNAL_PREFIXES = range(16, 29)
ACME_STAGING = "https://acme-staging-v02.api.letsencrypt.org/directory"
ACME_PRODUCTION = "https://acme-v02.api.letsencrypt.org/directory"
IDENTITY_HEADERS = ["Remote-User", "Remote-Groups", "Remote-Email", "Remote-Name"]
METHODS = ("headers", "oidc", "gate")
# How an OIDC app sends its client secret to the token endpoint (RFC 6749 §2.3.1); Authelia expects the first unless told.
TOKEN_AUTH_METHODS = ("client_secret_basic", "client_secret_post")
# Stripped from requests to apps without a gate secret, whether or not an app list still names them.
KNOWN_SECRET_HEADERS = ("X-Gate-Secret", "X-OpenTranscribe-Proxy-Secret")
GROUPS = ("Family", "Kids", "Admins")
APP_KEYS = frozenset(
    [
        "name",
        "id",
        "upstream",
        "method",
        "groups",
        "secret_header",
        "client_id",
        "client_name",
        "redirect_path",
        "token_auth_method",
    ]
)
LABEL = re.compile(r"[a-z][a-z0-9-]{0,30}")
UPSTREAM = re.compile(r"http://[A-Za-z0-9_.-]+:\d{1,5}")
URL_PATH = re.compile(r"/[A-Za-z0-9._~/-]*")
SECRET_HEADER = re.compile(r"X-[A-Za-z0-9-]+")
SECRET_VALUE = re.compile(r"[A-Za-z0-9_-]+")
CLIENT_NAME = re.compile(r"[\w .-]*")
DURATION = re.compile(r"[1-9]\d*[smhdwMy]")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
MIN_SECRET = 32
# The widest range that can still be one home network.
MIN_LAN_PREFIX = 16
# The test page echoes request headers, so it must never be given a secret.
CANARY = ("whoami", "hearth-gate-whoami")

Network = ipaddress.IPv4Network


class RenderError(RuntimeError):
    """An input the owner must fix; reported without a traceback."""


@dataclass(frozen=True)
class Settings:
    """What gate/.env says."""

    domain: str
    bind: ipaddress.IPv4Address
    lan: Network
    remember_me: str
    staging: bool
    email: str
    internal: Network

    @property
    def authelia_address(self) -> ipaddress.IPv4Address:
        """The last host of `internal`, outside the half Docker hands addresses out of (internal_pool)."""
        return self.internal.broadcast_address - 1

    @property
    def internal_pool(self) -> Network:
        return next(self.internal.subnets())

    @property
    def authelia_url(self) -> str:
        return f"http://{self.authelia_address}:{AUTHELIA_PORT}"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        def need(key: str) -> str:
            value = env.get(key, "").strip()
            if not value:
                raise RenderError(f"{key} is not set in gate/.env")
            return value

        try:
            bind = ipaddress.IPv4Address(need("GATE_BIND_ADDR"))
            lan = ipaddress.IPv4Network(need("GATE_LAN_SUBNET"))
            internal = ipaddress.IPv4Network(
                env.get("GATE_INTERNAL_SUBNET", "").strip() or INTERNAL_SUBNET
            )
        except ValueError as err:
            raise RenderError(f"an address in gate/.env is not valid: {err}") from err
        domain = need("GATE_DOMAIN").lower()
        remember_me = need("GATE_REMEMBER_ME")
        staging = need("GATE_ACME_STAGING")
        email = need("GATE_ACME_EMAIL")
        for key, value, ok in (
            ("GATE_DOMAIN", domain, DOMAIN.match(domain)),
            ("GATE_REMEMBER_ME", remember_me, DURATION.fullmatch(remember_me)),
            ("GATE_ACME_STAGING", staging, staging in ("true", "false")),
            ("GATE_ACME_EMAIL", email, EMAIL.fullmatch(email)),
        ):
            if not ok:
                raise RenderError(f"{key} is not valid: {value!r}")
        return cls(
            domain=domain,
            bind=bind,
            lan=lan,
            remember_me=remember_me,
            staging=staging == "true",
            email=email,
            internal=internal,
        )

    def host(self, name: str) -> str:
        return f"{name}.{self.domain}"


@dataclass(frozen=True)
class App:
    """One entry of gate/apps.yaml."""

    name: str
    id: str
    method: str
    upstream: str
    groups: tuple[str, ...]
    secret_header: str = ""
    client_id: str = ""
    client_name: str = ""
    redirect_path: str = ""
    token_auth_method: str = ""

    @property
    def network(self) -> str:
        """The app's own network: only Traefik and this app are on it."""
        return APP_NETWORK_PREFIX + self.id


def _need(ok: object, app: str, what: str) -> None:
    if not ok:
        raise RenderError(f"gate/apps.yaml, {app}: {what}")


def parse_app(raw: object) -> App:
    if not isinstance(raw, dict):
        raise RenderError("gate/apps.yaml: an entry is not a mapping")
    name = str(raw.get("name", ""))
    _need(LABEL.fullmatch(name), name or "an entry", "name must be a host label")
    _need(name != "auth", name, "auth is the sign-in page's own name")
    app_id = str(raw.get("id", ""))
    _need(LABEL.fullmatch(app_id), name, "id must be a short lower-case word")
    unknown = sorted(map(str, set(raw) - APP_KEYS))
    _need(not unknown, name, f"unknown key(s): {', '.join(unknown)}")
    method = raw.get("method")
    _need(method in METHODS, name, f"method must be one of {', '.join(METHODS)}")
    groups = raw.get("groups")
    _need(
        isinstance(groups, list) and groups and set(groups) <= set(GROUPS),
        name,
        f"groups must list some of {', '.join(GROUPS)}",
    )
    header = str(raw.get("secret_header", ""))
    _need(
        bool(header) == (method == "headers"),
        name,
        "secret_header goes with method headers, and only with it",
    )
    _need(
        not header or SECRET_HEADER.fullmatch(header),
        name,
        "secret_header must be an X- header",
    )

    upstream = str(raw.get("upstream", ""))
    _need(UPSTREAM.fullmatch(upstream), name, "upstream must be http://container:port")
    canary = name == CANARY[0] or f"//{CANARY[1]}:" in upstream
    _need(not (canary and header), name, "whoami echoes headers and gets no secret")

    client_id = str(raw.get("client_id", ""))
    client_name = str(raw.get("client_name", ""))
    redirect = str(raw.get("redirect_path", ""))
    token_auth = str(raw.get("token_auth_method", ""))
    if method == "oidc":
        _need(
            LABEL.fullmatch(client_id),
            name,
            "client_id must be a short lower-case word",
        )
        _need(
            CLIENT_NAME.fullmatch(client_name), name, "client_name has odd characters"
        )
        _need(
            not redirect or URL_PATH.fullmatch(redirect),
            name,
            "redirect_path must be a plain /path",
        )
        _need(
            not token_auth or token_auth in TOKEN_AUTH_METHODS,
            name,
            f"token_auth_method must be one of {', '.join(TOKEN_AUTH_METHODS)}",
        )
    return App(
        name=name,
        id=app_id,
        method=method,
        upstream=upstream,
        groups=tuple(groups),
        secret_header=header,
        client_id=client_id,
        client_name=client_name,
        redirect_path=redirect,
        token_auth_method=token_auth,
    )


def parse_apps(data: object) -> list[App]:
    raw = data.get("apps") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        raise RenderError("gate/apps.yaml has no apps list")
    apps = [parse_app(entry) for entry in raw]
    for what in ("name", "id"):
        seen = [getattr(app, what) for app in apps]
        twice = sorted({v for v in seen if seen.count(v) > 1})
        if twice:
            raise RenderError(
                f"gate/apps.yaml: {what} {', '.join(twice)} is used twice"
            )
    return apps


def load_apps(gate: Path) -> list[App]:
    path = gate / "apps.yaml"
    if not path.exists():
        raise RenderError("gate/apps.yaml is missing; run: scripts/gate.sh init")
    return parse_apps(yaml.safe_load(path.read_text(encoding="utf-8")))


def check_networks(settings: Settings, docker: Mapping[str, Sequence[Network]]) -> None:
    """Refuse addresses that would let something count as "at home" that is not.

    `docker` maps each Docker network's name to its IPv4 ranges.
    """
    lan = settings.lan
    if not lan.is_private or lan.is_loopback or lan.is_link_local:
        raise RenderError(f"GATE_LAN_SUBNET {lan} is not a private home range")
    if lan.prefixlen < MIN_LAN_PREFIX:
        raise RenderError(
            f"GATE_LAN_SUBNET {lan} is wider than a home network (/16 at most)"
        )
    for name, ranges in docker.items():
        clash = [r for r in ranges if r.overlaps(lan)]
        if clash:
            raise RenderError(
                f"GATE_LAN_SUBNET {lan} overlaps the Docker network {name} ({clash[0]}); "
                "its containers would count as at home"
            )
    if settings.bind.is_unspecified or settings.bind not in lan:
        raise RenderError(
            f"GATE_BIND_ADDR {settings.bind} must be the server's own address in GATE_LAN_SUBNET"
        )
    _check_internal(settings, docker)


def _check_internal(
    settings: Settings, docker: Mapping[str, Sequence[Network]]
) -> None:
    internal = settings.internal
    if not internal.is_private or internal.prefixlen not in INTERNAL_PREFIXES:
        raise RenderError(
            f"GATE_INTERNAL_SUBNET {internal} must be a private range, /16 to /28"
        )
    if internal.overlaps(settings.lan):
        raise RenderError(
            f"GATE_INTERNAL_SUBNET {internal} overlaps GATE_LAN_SUBNET; set another one in gate/.env"
        )
    for name, ranges in docker.items():
        if name != INTERNAL_NETWORK and any(r.overlaps(internal) for r in ranges):
            raise RenderError(
                f"GATE_INTERNAL_SUBNET {internal} overlaps the Docker network {name}; set another one in gate/.env"
            )


def read_secret(path: Path, what: str, fix: str) -> str:
    """A secret this script writes into a configuration file: private, long and plain."""
    if not path.is_file():
        raise RenderError(f"no {what}; run: {fix}")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise RenderError(f"{what} must be mode 600")
    value = path.read_text(encoding="utf-8").strip()
    if len(value) < MIN_SECRET:
        raise RenderError(f"{what} is shorter than {MIN_SECRET} characters")
    if not SECRET_VALUE.fullmatch(value):
        raise RenderError(f"{what} has characters other than A-Z a-z 0-9 _ -")
    return value


def gate_secrets(gate: Path, apps: Sequence[App]) -> dict[str, str]:
    secrets = {
        a.id: read_secret(
            gate / "secrets/gate_secret" / a.id,
            f"the gate secret of {a.id}",
            f"scripts/gate.sh add-app {a.id}",
        )
        for a in apps
        if a.secret_header
    }
    if len(set(secrets.values())) != len(secrets):
        raise RenderError(
            "two apps have the same secret; run: scripts/gate.sh rotate <app>"
        )
    return secrets


def oidc_clients(gate: Path, settings: Settings, apps: Sequence[App]) -> list[dict]:
    """The Authelia client of each OIDC app whose secret and callback path exist."""
    clients = []
    for app in (a for a in apps if a.method == "oidc"):
        digest = gate / "secrets/oidc" / f"{app.client_id}.digest"
        redirect_file = gate / "secrets/oidc" / f"{app.client_id}.redirect"
        redirect = (
            redirect_file.read_text(encoding="utf-8").strip()
            if redirect_file.exists()
            else app.redirect_path
        )
        if not digest.exists() or not redirect:
            log.warning(
                "%s: no OIDC client yet (scripts/gate.sh add-app %s --redirect PATH)",
                app.name,
                app.client_id,
            )
            continue
        client = {
            "client_id": app.client_id,
            "client_name": app.client_name or app.name,
            "client_secret": digest.read_text(encoding="utf-8").strip(),
            "redirect_uris": [f"https://{settings.host(app.name)}{redirect}"],
            "scopes": ["openid", "email", "profile", "groups"],
            "authorization_policy": policy_name(app),
            # Owner decision D4: no consent page for the household's own confidential app.
            "consent_mode": "implicit",
            "claims_policy": "household",
            "require_pkce": True,
            "pkce_challenge_method": "S256",
        }
        if app.token_auth_method:
            client["token_endpoint_auth_method"] = app.token_auth_method
        clients.append(client)
    return clients


def policy_name(app: App) -> str:
    return "_".join(group.lower() for group in app.groups) + "_lan"


def traefik_static(settings: Settings, template: str) -> str:
    return Template(template).substitute(
        acme_email=json.dumps(settings.email),
        acme_ca=ACME_STAGING if settings.staging else ACME_PRODUCTION,
        # Separate files: a stored staging certificate would otherwise be kept after the switch.
        acme_storage="/data/acme-staging.json"
        if settings.staging
        else "/data/acme.json",
    )


def valkey_config(password: str) -> str:
    """Sessions are written to disk, so a restart does not sign the household out."""
    lines = [
        "dir /data",
        "appendonly yes",
        "protected-mode yes",
        f'requirepass "{password}"',
    ]
    return (
        "# Written by scripts/gate_render.py. Holds a secret.\n"
        + "\n".join(lines)
        + "\n"
    )


def traefik_routes(
    settings: Settings, apps: Sequence[App], secrets: Mapping[str, str]
) -> dict:
    tls = {
        "certResolver": "le",
        "domains": [{"main": settings.domain, "sans": [f"*.{settings.domain}"]}],
    }
    named = {a.secret_header for a in apps if a.secret_header}
    secret_headers = sorted(named | set(KNOWN_SECRET_HEADERS))
    middlewares: dict = {
        "authelia": {
            "forwardAuth": {
                "address": f"{settings.authelia_url}/api/authz/forward-auth",
                "trustForwardHeader": True,
                "maxResponseBodySize": 8192,
                "authResponseHeaders": IDENTITY_HEADERS,
            }
        },
        # An empty value removes the header: what a client claims about itself never reaches an app.
        "strip-client-headers": {
            "headers": {
                "customRequestHeaders": dict.fromkeys(
                    [*IDENTITY_HEADERS, *secret_headers], ""
                )
            }
        },
        "secure-headers": {
            "headers": {
                "stsSeconds": 31536000,
                "contentTypeNosniff": True,
                "referrerPolicy": "same-origin",
            }
        },
    }

    def router(rule: str, service: str, chain: list[str]) -> dict:
        return {
            "rule": rule,
            "entryPoints": ["websecure"],
            "middlewares": chain,
            "service": service,
            "tls": tls,
        }

    def service(url: str) -> dict:
        return {"loadBalancer": {"servers": [{"url": url}]}}

    routers = {
        "auth": router(
            f"Host(`{settings.host('auth')}`)",
            "auth",
            ["strip-client-headers", "secure-headers"],
        )
    }
    services = {"auth": service(settings.authelia_url)}
    for app in apps:
        # authelia before the secret: a request that fails sign-in never reaches it. The strip comes before authelia,
        # so Authelia's own identity headers stay.
        chain = ["strip-client-headers", "authelia", "secure-headers"]
        if app.secret_header:
            # Its own secret replaces whatever the client sent; the other apps' secret headers are removed.
            headers = dict.fromkeys(secret_headers, "") | {
                app.secret_header: secrets[app.id]
            }
            middlewares[f"gate-secret-{app.id}"] = {
                "headers": {"customRequestHeaders": headers}
            }
            chain = ["authelia", f"gate-secret-{app.id}", "secure-headers"]
        rule = f"Host(`{settings.host(app.name)}`)"
        routers[app.name] = router(rule, app.name, chain)
        services[app.name] = service(app.upstream)
    return {
        "http": {"middlewares": middlewares, "routers": routers, "services": services}
    }


def compose_networks(settings: Settings, apps: Sequence[App]) -> dict:
    """The compose file that puts Traefik on each app's network and fixes Authelia's address on `internal`
    (https://docs.docker.com/reference/compose-file/services/#ipv4_address-ipv6_address,
    https://docs.docker.com/reference/compose-file/networks/#ipam).

    On an app's network Traefik answers to the sign-in page's name and the app's own, so a call an app makes from its
    container to the gate (OpenID Connect discovery, token, keys) reaches Traefik with a matching certificate.
    """
    auth = settings.host("auth")
    joined = {app.network: {"aliases": [auth, settings.host(app.name)]} for app in apps}
    address = {"ipv4_address": str(settings.authelia_address)}
    ipam = {
        "subnet": str(settings.internal),
        "ip_range": str(settings.internal_pool),
    }
    return {
        "services": {
            "authelia": {"networks": {"internal": address}},
            "traefik": {"networks": joined},
        },
        "networks": {
            "internal": {"ipam": {"config": [ipam]}},
            **{name: {"name": name, "external": True} for name in joined},
        },
    }


def access_rules(settings: Settings, apps: Sequence[App]) -> list[dict]:
    return [
        {
            "domain": settings.host(app.name),
            "networks": ["home"],
            "subject": [[f"group:{group}"] for group in app.groups],
            "policy": "one_factor",
        }
        for app in apps
    ]


def authelia_config(
    settings: Settings,
    apps: Sequence[App],
    clients: Sequence[dict],
    template: str,
    oidc_template: str,
) -> str:
    identity_providers = ""
    if clients:
        used = {c["authorization_policy"] for c in clients}
        policies = {
            policy_name(app): {
                "default_policy": "deny",
                "rules": [
                    {
                        "policy": "one_factor",
                        "subject": [[f"group:{g}"] for g in app.groups],
                        "networks": ["home"],
                    }
                ],
            }
            for app in apps
            if app.method == "oidc" and policy_name(app) in used
        }
        identity_providers = Template(oidc_template).substitute(
            authorization_policies=json.dumps(policies),
            clients=json.dumps(list(clients)),
        )
    rules = yaml.safe_dump(access_rules(settings, apps), sort_keys=False)
    return Template(template).substitute(
        domain=json.dumps(settings.domain),
        authelia_url=json.dumps(f"https://{settings.host('auth')}"),
        default_url=json.dumps(f"https://{settings.host('suite')}"),
        remember_me=json.dumps(settings.remember_me),
        lan_subnet=json.dumps(str(settings.lan)),
        access_rules="".join(f"    {line}\n" for line in rules.splitlines()).rstrip(),
        identity_providers=identity_providers,
    )


def docker_subnets() -> dict[str, list[Network]]:
    """Every Docker network and its IPv4 ranges."""

    def docker(*args: str) -> str:
        done = subprocess.run(
            ["docker", "network", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if done.returncode != 0:
            raise RenderError(f"docker network {args[0]} failed: {done.stderr.strip()}")
        return done.stdout

    ids = docker("ls", "-q").split()
    out: dict[str, list[Network]] = {}
    for found in json.loads(docker("inspect", *ids)):
        configs = (found.get("IPAM") or {}).get("Config") or []
        ranges = [ipaddress.ip_network(c["Subnet"]) for c in configs if "Subnet" in c]
        out[found["Name"]] = [r for r in ranges if r.version == 4]
    return out


def write_atomic(path: Path, text: str) -> None:
    """Replace a file a running container watches, mode 600."""
    temporary = path.with_name(f".{path.name}.tmp")
    write_private(temporary, text)
    os.replace(temporary, path)


def render(gate: Path, docker: Mapping[str, Sequence[Network]]) -> list[Path]:
    """Everything is checked and built first, so a refusal leaves the last good files alone."""
    env_file = gate / ".env"
    if not env_file.exists():
        raise RenderError("gate/.env is missing; run: scripts/gate.sh init")
    settings = Settings.from_env(read_env(env_file))
    apps = load_apps(gate)
    check_networks(settings, docker)
    secrets = gate_secrets(gate, apps)
    clients = oidc_clients(gate, settings, apps)
    password = read_secret(
        gate / "secrets/valkey_password",
        "secrets/valkey_password",
        "scripts/gate.sh init",
    )

    def template(name: str) -> str:
        return (gate / name).read_text(encoding="utf-8")

    routes = yaml.safe_dump(traefik_routes(settings, apps, secrets), sort_keys=False)
    networks = yaml.safe_dump(compose_networks(settings, apps), sort_keys=False)
    files = {
        "compose.networks.yaml": "# Written by scripts/gate_render.py.\n" + networks,
        "traefik/traefik.yaml": traefik_static(
            settings, template("traefik/traefik.yaml.tmpl")
        ),
        "traefik/routes.yaml": "# Written by scripts/gate_render.py. Holds secrets.\n"
        + routes,
        "valkey/valkey.conf": valkey_config(password),
        "authelia/configuration.yml": authelia_config(
            settings,
            apps,
            clients,
            template("authelia/configuration.yml.tmpl"),
            template("authelia/oidc.yml.tmpl"),
        ),
    }
    oidc = [app.name for app in apps if app.method == "oidc"]
    if settings.staging and oidc:
        log.warning(
            "GATE_ACME_STAGING is true: sign-in by OpenID Connect (%s) fails until the gate has a production "
            "certificate; set it to false in gate/.env and run scripts/gate.sh up (docs/GATE.md)",
            ", ".join(oidc),
        )
    written = []
    for name, text in files.items():
        path = gate / ".rendered" / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_atomic(path, text)
        written.append(path)
    return written


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="gate: %(message)s")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--gate-dir", type=Path, default=GATE_DIR)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        written = render(args.gate_dir, docker_subnets())
    except (RenderError, OSError, subprocess.TimeoutExpired, yaml.YAMLError) as err:
        log.error("%s", err)
        return 1
    log.info("rendered %s", ", ".join(p.name for p in written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
