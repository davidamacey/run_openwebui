#!/usr/bin/env python3
"""Accounts, keys and checks for the shared ntfy in edge/compose.yaml (docs/REMOTE_ACCESS.md).

    python3 -I scripts/edge.py init --domain <domain> [--app-env ring=<path>] [--app-env hearth=<path>]
    python3 -I scripts/edge.py add-app <name> [--app-env <name>=<path>]
    python3 -I scripts/edge.py rotate <name|phone> [--app-env <name>=<path>]
    python3 -I scripts/edge.py check [--to-phone]
    python3 -I scripts/edge.py notify <title> <message> [--priority 1-5] [--tags a,b] [--click URL]

Users, topic rules and tokens are declared to ntfy through NTFY_AUTH_USERS, NTFY_AUTH_ACCESS and NTFY_AUTH_TOKENS
(https://docs.ntfy.sh/config/#access-control: `user:hash:role`, `user:topic-pattern:access`, `user:token:label`).
Hashes and tokens come from the pinned ntfy image itself (`ntfy user hash`, `ntfy token generate`). The phone gets one
read-only user over every topic; each app gets a write-only user over its own topics, used through its token.

Secrets go only into edge/.env (mode 600) and into the app env files named with --app-env; nothing secret is printed.
"""

from __future__ import annotations

import argparse
import datetime
import getpass
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path

import yaml

log = logging.getLogger("edge")

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "edge/compose.yaml"
ENV_FILE = ROOT / "edge/.env"
PHONE_PASSWORD_FILE = ROOT / "edge/phone_password"
DEFAULT_APPS = ("ring", "hearth", "host")
PHONE = "phone"
NAME = re.compile(r"^[a-z][a-z0-9]{1,15}$")
DOMAIN = re.compile(r"^(?=.{4,200}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$")
BCRYPT = re.compile(r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}")
TOKEN = re.compile(r"^tk_[a-z0-9]{29}$")
MIN_PASSWORD = 12
# What each app reads from its own env file: (publish URL, token). Apps not listed use the generic names.
APP_VARS = {
    "ring": ("NTFY_PUBLISH_URL", "NTFY_TOKEN"),
    "hearth": ("HEARTH_NTFY_URL", "HEARTH_NTFY_TOKEN"),
}
GENERIC_VARS = ("NTFY_PUBLISH_URL", "NTFY_TOKEN")
# Apps whose own settings also carry the phone-facing address (OpenRingDetector links pictures from it).
NEEDS_BASE_URL = {"ring"}
INTERNAL_URL = "http://homelab-ntfy"
TUNNEL_CONTAINER = (
    "hearth-edge-cloudflared-1"  # project hearth-edge, service cloudflared
)
# The sign-in gate's networks, one per app and its own (gate/compose.yaml): the tunnel must never be on one.
APP_NETWORK_PREFIX = "gate_"
GATE_NETWORK_PREFIXES = (APP_NETWORK_PREFIX, "hearth-gate_")
TIMEOUT_S = 10


class EdgeError(RuntimeError):
    """A problem the owner must fix; reported without a traceback."""


def ntfy_image(compose: Path = COMPOSE) -> str:
    return yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]["ntfy"][
        "image"
    ]


def run_ntfy(args: Sequence[str], stdin: str = "") -> str:
    """Run the pinned ntfy image once and return its standard output."""
    done = subprocess.run(
        ["docker", "run", "--rm", "-i", ntfy_image(), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if done.returncode != 0:
        raise EdgeError(f"ntfy {' '.join(args)} failed (exit {done.returncode})")
    return done.stdout


def hash_password(password: str) -> str:
    found = BCRYPT.search(run_ntfy(["user", "hash"], f"{password}\n{password}\n"))
    if not found:
        raise EdgeError("ntfy user hash gave no bcrypt hash")
    return found.group(0)


def new_token() -> str:
    token = run_ntfy(["token", "generate"]).strip()
    if not TOKEN.match(token):
        raise EdgeError("ntfy token generate gave an unexpected value")
    return token


def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines; single or double quotes around a value are removed."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not match:
            continue
        key, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, 0o600)


def upsert_env(
    path: Path, updates: dict[str, str], quote: Sequence[str] = ()
) -> dict[str, str]:
    """Set KEY=VALUE lines in place (appending missing keys) and return the old values that were replaced."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    old: dict[str, str] = {}
    pending = dict(updates)
    for i, line in enumerate(lines):
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=", line)
        if match and match.group(1) in pending:
            key = match.group(1)
            old[key] = line.split("=", 1)[1]
            lines[i] = _line(key, pending.pop(key), key in quote)
    lines += [_line(key, value, key in quote) for key, value in pending.items()]
    write_private(path, "\n".join(lines) + "\n")
    return old


def _line(key: str, value: str, quoted: bool) -> str:
    # Compose leaves single-quoted values alone; bcrypt hashes are full of `$`.
    return f"{key}='{value}'" if quoted else f"{key}={value}"


class Accounts:
    """The three declared lists, kept in order, keyed by user."""

    def __init__(self, env: dict[str, str]):
        self.users = _entries(env.get("NTFY_AUTH_USERS", ""))
        self.access = _entries(env.get("NTFY_AUTH_ACCESS", ""))
        self.tokens = _entries(env.get("NTFY_AUTH_TOKENS", ""))

    def as_env(self) -> dict[str, str]:
        return {
            "NTFY_AUTH_USERS": _join(self.users),
            "NTFY_AUTH_ACCESS": _join(self.access),
            "NTFY_AUTH_TOKENS": _join(self.tokens),
        }

    def apps(self) -> list[str]:
        return [
            user.removeprefix("pub-") for user in self.users if user.startswith("pub-")
        ]

    def token_of(self, app: str) -> str:
        entry = self.tokens.get(f"pub-{app}")
        if not entry:
            raise EdgeError(f"no token for app '{app}' in edge/.env")
        return entry.split(":")[0]


def _entries(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        user, rest = item.split(":", 1)
        out[user] = rest
    return out


def _join(entries: dict[str, str]) -> str:
    return ",".join(f"{user}:{rest}" for user, rest in entries.items())


class Edge:
    """Changes edge/.env and the apps' env files. `hasher`, `tokens` and `ask` are swapped in tests."""

    def __init__(
        self,
        env_file: Path = ENV_FILE,
        hasher: Callable[[str], str] = hash_password,
        tokens: Callable[[], str] = new_token,
        ask: Callable[[], str] | None = None,
    ):
        self.env_file = env_file
        self.hasher = hasher
        self.tokens = tokens
        self.ask = ask or ask_phone_password

    @property
    def env(self) -> dict[str, str]:
        return read_env(self.env_file)

    def init(self, domain: str, apps: Sequence[str], app_env: dict[str, Path]) -> None:
        if self.env.get("NTFY_AUTH_USERS"):
            raise EdgeError("edge/.env already has accounts; use add-app or rotate")
        domain = domain.strip().lower().rstrip(".")
        if not DOMAIN.match(domain):
            raise EdgeError("that does not look like a domain name (example.org)")
        prefix = secrets.token_hex(4)
        accounts = Accounts({})
        accounts.users[PHONE] = f"{self.hasher(self.ask())}:user"
        accounts.access[PHONE] = f"{prefix}-*:read-only"
        for app in apps:
            self._add(accounts, prefix, app)
        settings = {
            "NTFY_BASE_URL": f"https://ntfy.{domain}",
            "EDGE_TOPIC_PREFIX": prefix,
            **accounts.as_env(),
        }
        upsert_env(self.env_file, settings, quote=list(accounts.as_env()))
        log.info(
            "wrote %s (phone user and apps: %s)", self.env_file.name, ", ".join(apps)
        )
        self._report_topics(prefix, accounts.apps())
        self.write_app_envs(app_env)

    def add_app(self, app: str, app_env: dict[str, Path]) -> None:
        env = self.env
        prefix = env.get("EDGE_TOPIC_PREFIX", "")
        if not prefix:
            raise EdgeError("edge/.env has no accounts yet; run init first")
        accounts = Accounts(env)
        if f"pub-{app}" in accounts.users:
            raise EdgeError(f"app '{app}' exists; use rotate to give it a new token")
        self._add(accounts, prefix, app)
        upsert_env(self.env_file, accounts.as_env(), quote=list(accounts.as_env()))
        log.info("added app %s; topic %s-%s", app, prefix, app)
        self.write_app_envs(app_env)

    def rotate(self, who: str, app_env: dict[str, Path]) -> None:
        env = self.env
        accounts = Accounts(env)
        if who == PHONE:
            accounts.users[PHONE] = f"{self.hasher(self.ask())}:user"
        else:
            if f"pub-{who}" not in accounts.users:
                raise EdgeError(f"no app '{who}' in edge/.env")
            accounts.tokens[f"pub-{who}"] = f"{self.tokens()}:{who}"
        upsert_env(self.env_file, accounts.as_env(), quote=list(accounts.as_env()))
        log.info(
            "new %s for %s; restart ntfy: scripts/edge.sh up",
            "password" if who == PHONE else "token",
            who,
        )
        self.write_app_envs(app_env)

    def write_app_envs(self, app_env: dict[str, Path]) -> None:
        env = self.env
        accounts = Accounts(env)
        prefix = env["EDGE_TOPIC_PREFIX"]
        for app, path in app_env.items():
            url_key, token_key = APP_VARS.get(app, GENERIC_VARS)
            updates = {
                url_key: f"{INTERNAL_URL}/{prefix}-{app}",
                token_key: accounts.token_of(app),
            }
            if app in NEEDS_BASE_URL:
                updates["NTFY_BASE_URL"] = env["NTFY_BASE_URL"]
            old = upsert_env(path, updates)
            if old:
                stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                backup = path.with_name(path.name + ".pre-edge")
                before = backup.read_text(encoding="utf-8") if backup.exists() else ""
                body = "".join(f"{k}={v}\n" for k, v in old.items())
                write_private(
                    backup, f"{before}# replaced by scripts/edge.py on {stamp}\n{body}"
                )
            log.info("wrote %s to %s", ", ".join(updates), path)

    def _add(self, accounts: Accounts, prefix: str, app: str) -> None:
        if not NAME.match(app) or app == PHONE:
            raise EdgeError(
                f"app name '{app}': 2-16 lower-case letters or digits, starting with a letter"
            )
        user = f"pub-{app}"
        # Nobody signs in as a publisher; a random password nobody keeps, the token is what the app uses.
        accounts.users[user] = f"{self.hasher(secrets.token_urlsafe(24))}:user"
        accounts.access[user] = f"{prefix}-{app}*:write-only"
        accounts.tokens[user] = f"{self.tokens()}:{app}"

    @staticmethod
    def _report_topics(prefix: str, apps: Sequence[str]) -> None:
        log.info(
            "subscribe on the phone to: %s",
            ", ".join(f"{prefix}-{app}" for app in apps),
        )


def ask_phone_password() -> str:
    first = getpass.getpass(
        f"password for the phone user (at least {MIN_PASSWORD} characters): "
    )
    if len(first) < MIN_PASSWORD:
        raise EdgeError(f"the password needs at least {MIN_PASSWORD} characters")
    if getpass.getpass("again: ") != first:
        raise EdgeError("the two passwords differ")
    return first


# No 0/o, 1/l/i: the password is read off a screen and typed on a phone.
READABLE = "abcdefghjkmnpqrstuvwxyz23456789"


def readable_password(groups: int = 5) -> str:
    """Five groups of four, about 99 bits: strong, and easy to type on a phone keyboard."""
    return "-".join(
        "".join(secrets.choice(READABLE) for _ in range(4)) for _ in range(groups)
    )


def generated_phone_password(path: Path, replace: bool = False) -> str:
    """A new phone password; `save_phone_password` writes it only once edge/.env holds its hash."""
    if path.exists() and not replace:
        raise EdgeError(f"{path.name} exists; delete it first to make a new one")
    return readable_password()


def save_phone_password(path: Path, password: str) -> None:
    """Kept only in a mode 600 file the owner reads; written last, so the file never names a password
    the server does not have (2026-12-22: a rotation that failed at hashing left the file out of step)."""
    write_private(path, password + "\n")
    log.info("phone password saved to %s", path.name)


def publish(
    base: str, topic: str, token: str | None, text: str, headers: dict[str, str]
) -> int:
    """POST one message and return the HTTP status (https://docs.ntfy.sh/publish/)."""
    sent = dict(headers)
    if token:
        sent["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{base}/{topic}", data=text.encode(), headers=sent, method="POST"
    )
    return _status(request)


def read_poll(base: str, topic: str, token: str) -> int:
    request = urllib.request.Request(
        f"{base}/{topic}/json?poll=1", headers={"Authorization": f"Bearer {token}"}
    )
    return _status(request)


def _status(request: urllib.request.Request) -> int:
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as answer:
            return answer.status
    except urllib.error.HTTPError as err:
        return err.code


def local_base(env: dict[str, str]) -> str:
    return f"http://127.0.0.1:{env.get('EDGE_NTFY_PORT') or '9570'}"


def run_docker(command: Sequence[str]) -> str:
    """Standard output of a docker command, empty when it fails."""
    done = subprocess.run(
        list(command), capture_output=True, text=True, check=False, timeout=60
    )
    return done.stdout if done.returncode == 0 else ""


def tunnel_row(
    env: dict[str, str], run: Callable[[Sequence[str]], str] = run_docker
) -> tuple[str, str]:
    """The tunnel reaches ntfy and nothing else: ("pass" | "FAIL" | "skip", why).

    The routes are kept at Cloudflare; the running cloudflared serves what it received on its metrics port
    (/config), read from a throwaway container that shares its network namespace.
    """
    found = run(
        [
            "docker",
            "inspect",
            "-f",
            "{{json .NetworkSettings.Networks}}",
            TUNNEL_CONTAINER,
        ]
    )
    if not found.strip():
        return (
            "skip",
            "tunnel: cloudflared is not running, so its routes were not checked",
        )
    gate = [n for n in json.loads(found) if n.startswith(GATE_NETWORK_PREFIXES)]
    if gate:
        return "FAIL", f"tunnel: cloudflared is on {', '.join(gate)}"
    served = run(
        ["docker", "run", "--rm", "--network", f"container:{TUNNEL_CONTAINER}"]
        + ["--entrypoint", "wget", ntfy_image(), "-q", "-O", "-", "-T", "10"]
        + ["http://127.0.0.1:2000/config"]
    )
    try:
        ingress = json.loads(served)["config"]["ingress"]
        routes = [(r.get("hostname") or "", r.get("service")) for r in ingress]
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        return "FAIL", "tunnel: its routes could not be read"
    host = env.get("NTFY_BASE_URL", "").removeprefix("https://")
    if routes != [(host, "http://homelab-ntfy:80"), ("", "http_status:404")]:
        return (
            "FAIL",
            "tunnel: routes are not exactly the ntfy host and the 404 catch-all",
        )
    return "pass", "tunnel: routes ntfy only and is off the gate's networks"


def check(
    env: dict[str, str],
    to_phone: bool,
    tunnel: Callable[[dict[str, str]], tuple[str, str]] | None = None,
) -> bool:
    """The access rules, from this machine through ntfy's loopback port. Prints pass or fail per line, no secrets."""
    base, prefix = local_base(env), env.get("EDGE_TOPIC_PREFIX", "")
    if not prefix:
        raise EdgeError("edge/.env has no accounts yet; run: scripts/edge.sh init")
    accounts = Accounts(env)
    apps = accounts.apps()
    rows: list[tuple[str, int, int]] = [
        (
            "anonymous publish",
            publish(base, f"{prefix}-{apps[0]}", None, "check", {}),
            403,
        ),
    ]
    for i, app in enumerate(apps):
        token = accounts.token_of(app)
        other = apps[(i + 1) % len(apps)]
        rows.append(
            (
                f"{app} publishes to its topic",
                publish(base, f"{prefix}-{app}", token, "check", {}),
                200,
            )
        )
        if other != app:
            rows.append(
                (
                    f"{app} publishes to {other}'s topic",
                    publish(base, f"{prefix}-{other}", token, "x", {}),
                    403,
                )
            )
        rows.append(
            (f"{app} reads its topic", read_poll(base, f"{prefix}-{app}", token), 403)
        )
    ok = True
    for label, got, want in rows:
        ok &= got == want
        print(f"{'pass' if got == want else 'FAIL'}  {label}: {got} (want {want})")
    if tunnel:
        result, text = tunnel(env)
        ok &= result != "FAIL"
        print(f"{result}  {text}")
    if to_phone:
        for app in apps:
            status = publish(
                base,
                f"{prefix}-{app}",
                accounts.token_of(app),
                f"Test from hearth-edge for the {app} topic.",
                {"Title": f"hearth-edge test ({app})", "Tags": "white_check_mark"},
            )
            print(
                f"{'sent' if status == 200 else 'FAIL'}  test message to the {app} topic: {status}"
            )
            ok &= status == 200
    return ok


def notify(
    env: dict[str, str], title: str, message: str, priority: int, tags: str, click: str
) -> None:
    prefix = env.get("EDGE_TOPIC_PREFIX", "")
    if not prefix:
        raise EdgeError("edge/.env has no accounts yet; run: scripts/edge.sh init")
    headers = {"Priority": str(priority)}
    if title:
        headers["Title"] = title if title.isascii() else _rfc2047(title)
    if tags:
        headers["Tags"] = tags
    if click:
        headers["Click"] = click
    status = publish(
        local_base(env),
        f"{prefix}-host",
        Accounts(env).token_of("host"),
        message,
        headers,
    )
    if status != 200:
        raise EdgeError(f"ntfy answered {status}")


def _rfc2047(text: str) -> str:
    from email.header import Header

    return Header(text, "utf-8").encode()


def app_envs(pairs: Sequence[str]) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for pair in pairs:
        app, sep, path = pair.partition("=")
        if not sep or not path:
            raise EdgeError(f"--app-env wants <app>=<path>, got '{pair}'")
        out[app] = Path(path).expanduser().resolve()
    return out


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="make the phone user and one publisher per app")
    init.add_argument(
        "--domain", help="the domain on Cloudflare; ntfy is served as ntfy.<domain>"
    )
    init.add_argument("--apps", default=",".join(DEFAULT_APPS))
    init.add_argument(
        "--generate-phone-password",
        action="store_true",
        help="make a random phone password and save it to edge/phone_password (mode 600) instead of asking",
    )
    env_cmd = sub.add_parser(
        "app-env", help="write an app's ntfy address and token into its env file"
    )
    add = sub.add_parser("add-app", help="one more publishing app")
    add.add_argument("app")
    rot = sub.add_parser(
        "rotate", help="new token for an app, or new password for the phone"
    )
    rot.add_argument("who")
    rot.add_argument(
        "--generate-phone-password",
        action="store_true",
        help="for phone: a new easy-to-type password, saved to edge/phone_password (mode 600)",
    )
    for each in (init, add, rot, env_cmd):
        each.add_argument("--app-env", action="append", default=[], metavar="APP=PATH")
    chk = sub.add_parser("check", help="test the access rules")
    chk.add_argument(
        "--to-phone", action="store_true", help="also send one test message per topic"
    )
    note = sub.add_parser(
        "notify", help="send a message from this machine (topic <prefix>-host)"
    )
    note.add_argument("title")
    note.add_argument("message")
    note.add_argument("--priority", type=int, choices=range(1, 6), default=3)
    note.add_argument("--tags", default="")
    note.add_argument("--click", default="")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="edge: %(message)s")
    args = parse_args(sys.argv[1:] if argv is None else argv)
    edge = Edge()
    try:
        if args.command == "init":
            domain = args.domain or input("your domain on Cloudflare (example.org): ")
            apps = [a.strip() for a in args.apps.split(",") if a.strip()]
            new = (
                generated_phone_password(PHONE_PASSWORD_FILE)
                if args.generate_phone_password
                else None
            )
            if new:
                edge.ask = lambda: new
            edge.init(domain, apps, app_envs(args.app_env))
            if new:
                save_phone_password(PHONE_PASSWORD_FILE, new)
        elif args.command == "app-env":
            edge.write_app_envs(app_envs(args.app_env))
        elif args.command == "add-app":
            edge.add_app(args.app, app_envs(args.app_env))
        elif args.command == "rotate":
            new = None
            if args.who == PHONE and args.generate_phone_password:
                new = generated_phone_password(PHONE_PASSWORD_FILE, replace=True)
                edge.ask = lambda: new
            edge.rotate(args.who, app_envs(args.app_env))
            if new:
                save_phone_password(PHONE_PASSWORD_FILE, new)
        elif args.command == "check":
            return 0 if check(edge.env, args.to_phone, tunnel_row) else 1
        else:
            notify(
                edge.env, args.title, args.message, args.priority, args.tags, args.click
            )
    except (EdgeError, OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as err:
        log.error("%s", err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
