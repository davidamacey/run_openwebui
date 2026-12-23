#!/usr/bin/env python3
"""Set up the sign-in gate and look after its people and app secrets (gate/, docs/GATE.md).

    python3 -I scripts/gate.py init --domain home.<domain> --lan-subnet <range> --bind <address> --email <address>
    python3 -I scripts/gate.py add-user <name> --group Family [--group Admins] --email <address> [--ask]
    python3 -I scripts/gate.py add-user --test
    python3 -I scripts/gate.py remove-user <name>
    python3 -I scripts/gate.py add-app <app> [--redirect /callback/path]
    python3 -I scripts/gate.py rotate <app>
    python3 -I scripts/gate.py networks

Secrets are written mode 600 into gate/secrets/ (test-account passwords into .claude/work/); only names are printed.
Password and client-secret hashes come from the pinned Authelia image (`authelia crypto hash generate`,
https://www.authelia.com/reference/guides/passwords/).
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves it out

import gate_render as render_  # needs the line above

from edge import read_env, readable_password, write_private  # as above

log = logging.getLogger("gate")

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "gate/compose.yaml"
USER_NAME = re.compile(r"[a-z][a-z0-9._-]{1,31}")
MIN_PASSWORD = 12
# On each app's network, naming the app: how the gate knows a network is one it made.
NETWORK_LABEL = "hearth.gate.app"
RANDOM_SECRETS = (
    "session_secret",
    "storage_key",
    "reset_jwt_secret",
    "oidc_hmac_secret",
    "valkey_password",
)
TEST_USERS = (
    ("t-family", ["Family"]),
    ("t-family2", ["Family"]),
    ("t-kid", ["Kids"]),
    ("t-admin", ["Family", "Admins"]),
)


class GateError(RuntimeError):
    """A problem the owner must fix; reported without a traceback. `detail` is a command's output."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


def run_command(command: list[str], stdin: str = "") -> str:
    done = subprocess.run(
        command, input=stdin, capture_output=True, text=True, check=False, timeout=180
    )
    if done.returncode != 0:
        raise GateError(
            f"{' '.join(command[:3])} failed (exit {done.returncode})",
            done.stdout + done.stderr,
        )
    return done.stdout


def image(service: str) -> str:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"][service][
        "image"
    ]


class Admin:
    """Everything that changes gate/. `run`, `subnets` (the Docker networks) and `work` are swapped in tests."""

    def __init__(
        self,
        gate: Path = render_.GATE_DIR,
        run: Callable[..., str] = run_command,
        subnets: Callable[[], Mapping] = render_.docker_subnets,
        work: Path = ROOT / ".claude/work",
    ):
        self.gate = gate
        self.run = run
        self.subnets = subnets
        self.work = work

    @property
    def users_file(self) -> Path:
        return self.gate / "data/authelia/users_database.yml"

    # --- init ----------------------------------------------------------------------------------------------------

    def init(
        self, domain: str = "", lan: str = "", bind: str = "", email: str = ""
    ) -> None:
        """Make what is missing. Settings and secrets that exist are never changed."""
        env_file = self.gate / ".env"
        given = {
            "--domain": domain,
            "--lan-subnet": lan,
            "--bind": bind,
            "--email": email,
        }
        if env_file.exists():
            if any(given.values()):
                raise GateError(
                    "gate/.env exists; edit gate/.env instead of passing settings"
                )
            env = read_env(env_file)
        else:
            missing = [flag for flag, value in given.items() if not value]
            if missing:
                raise GateError(f"the first init needs {', '.join(missing)}")
            env = {
                "GATE_DOMAIN": domain.strip().lower().rstrip("."),
                "GATE_BIND_ADDR": bind,
                "GATE_LAN_SUBNET": lan,
                "GATE_REMEMBER_ME": "1y",
                "GATE_ACME_STAGING": "true",
                "GATE_ACME_EMAIL": email,
            }
        # Checked before anything is written.
        render_.check_networks(render_.Settings.from_env(env), self.subnets())
        if not env_file.exists():
            write_private(env_file, "".join(f"{k}={v}\n" for k, v in env.items()))
        self._make_folders()
        apps_file = self.gate / "apps.yaml"
        if not apps_file.exists():
            shutil.copy(self.gate / "apps.example.yaml", apps_file)
        self.make_networks()
        self._make_secrets()
        log.info("settings are in gate/.env, the app list in gate/apps.yaml")
        if not (self.gate / "secrets/cf_dns_token").exists():
            log.info(
                "still yours to do: save the Cloudflare token to gate/secrets/cf_dns_token"
            )

    def make_networks(self) -> None:
        """Make each app's network where it is missing; the gate's compose file and the app's overlay call it external.
        One that exists must be as this makes it.

        Internal (https://docs.docker.com/reference/cli/docker/network/create/#network-internal-mode): only Traefik
        and the app meet on it, and no traffic leaves or enters the server by it.
        """
        existing = self.subnets()
        for app in self.apps():
            if app.network in existing:
                self._check_network(app)
                continue
            label = f"{NETWORK_LABEL}={app.id}"
            self.run(
                ["docker", "network", "create", "--internal", "--label", label]
                + [app.network]
            )
            log.info("made the network %s", app.network)

    def _check_network(self, app: render_.App) -> None:
        """A network of that name from elsewhere may have a way out, or members the gate knows nothing of."""
        out = self.run(["docker", "network", "inspect", app.network])
        found = json.loads(out)[0]
        wrong = []
        if found.get("Driver") != "bridge":
            wrong.append(f"its driver is {found.get('Driver')}, not bridge")
        if found.get("Internal") is not True:
            wrong.append("it is not internal")
        if (found.get("Labels") or {}).get(NETWORK_LABEL) != app.id:
            wrong.append(f"it lacks the label {NETWORK_LABEL}={app.id}")
        if wrong:
            raise GateError(
                f"the network {app.network} exists and is not as the gate makes it: {'; '.join(wrong)}. "
                f"Disconnect its containers, run `docker network rm {app.network}` and try again"
            )

    def _make_folders(self) -> None:
        for name in (
            "secrets",
            "secrets/gate_secret",
            "secrets/oidc",
            "secrets/passwords",
            "data",
            "data/authelia",
            "data/acme",
            "data/valkey",
            ".rendered",
            ".rendered/traefik",
            ".rendered/authelia",
            ".rendered/valkey",
        ):
            folder = self.gate / name
            folder.mkdir(exist_ok=True)
            folder.chmod(0o700)

    def _make_secrets(self) -> None:
        for name in RANDOM_SECRETS:
            self._new_secret(self.gate / "secrets" / name)
        key = self.gate / "secrets/oidc_jwks.pem"
        if not key.exists():
            write_private(
                key,
                self.run(
                    ["openssl", "genpkey", "-quiet", "-algorithm", "RSA"]
                    + ["-pkeyopt", "rsa_keygen_bits:4096"]
                ),
            )
        for app in self.apps():
            if app.secret_header:
                self._new_secret(self.gate / "secrets/gate_secret" / app.id)

    @staticmethod
    def _new_secret(path: Path, replace: bool = False) -> None:
        if replace or not path.exists():
            write_private(path, secrets.token_urlsafe(48) + "\n")

    # --- the configuration check ---------------------------------------------------------------------------------

    def validate(self) -> None:
        """`authelia config validate` on the rendered file, with the environment and secrets compose gives it."""
        compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
        service = compose["services"]["authelia"]
        mounts = {"/config": self.gate / ".rendered/authelia"}
        for name in service["secrets"]:
            mounts[f"/run/secrets/{name}"] = (
                self.gate / compose["secrets"][name]["file"]
            )
        missing = [str(path) for path in mounts.values() if not path.exists()]
        if missing:
            # Docker would make an empty, root-owned folder where a mounted file is missing.
            raise GateError(
                f"missing {', '.join(missing)}; run scripts/gate.sh init and render"
            )
        command = ["docker", "run", "--rm", "--network", "none"]
        command += ["--user", f"{os.getuid()}:{os.getgid()}"]
        for key, value in service["environment"].items():
            if "${" not in value:
                command += ["-e", f"{key}={value}"]
        for target, source in mounts.items():
            command += ["-v", f"{source}:{target}:ro"]
        try:
            self.run([*command, image("authelia"), "authelia", "config", "validate"])
        except GateError as err:
            for line in err.detail.splitlines():
                if line.strip().startswith(("- ", "Error")):
                    log.error("%s", line.strip())
            raise GateError("the rendered Authelia configuration is not valid") from err
        log.info("Authelia accepts the configuration")

    # --- people --------------------------------------------------------------------------------------------------

    def _users(self) -> dict:
        if not self.users_file.exists():
            return {}
        data = yaml.safe_load(self.users_file.read_text(encoding="utf-8")) or {}
        return data.get("users") or {}

    def _save_users(self, users: Mapping) -> None:
        render_.write_atomic(
            self.users_file, yaml.safe_dump({"users": dict(users)}, sort_keys=False)
        )

    def _hash(self, password: str) -> str:
        # Over standard input, so the password is in no command line on this side.
        script = (
            "IFS= read -r p && "
            'exec authelia crypto hash generate argon2 --no-confirm --password "$p"'
        )
        command = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--entrypoint",
            "sh",
        ]
        out = self.run(
            [*command, image("authelia"), "-c", script], stdin=password + "\n"
        )
        found = re.search(r"^Digest: (\$argon2id\$\S+)$", out, re.MULTILINE)
        if not found:
            raise GateError("Authelia gave no password hash")
        return found.group(1)

    def add_user(
        self,
        name: str,
        groups: Sequence[str],
        email: str,
        display: str = "",
        password: str = "",
        saved: bool = True,
    ) -> str:
        """Add a person and return their password. A generated one is kept for the owner to hand over."""
        if not self.users_file.parent.is_dir():
            raise GateError("run scripts/gate.sh init first")
        if not USER_NAME.fullmatch(name):
            raise GateError(
                "a user name is 2-32 of a-z 0-9 . _ - and starts with a letter"
            )
        if not groups or not set(groups) <= set(render_.GROUPS):
            raise GateError(f"each person needs a group: {', '.join(render_.GROUPS)}")
        email = email.strip().lower()
        if not render_.EMAIL.fullmatch(email):
            raise GateError(
                "an e-mail address is required (the same one as their Hearth account)"
            )
        users = self._users()
        if name in users:
            raise GateError(f"user {name} exists")
        # Hearth and OpenTranscribe find accounts by e-mail: two people with one would share them.
        if any(str(u.get("email", "")).lower() == email for u in users.values()):
            raise GateError("another user has that e-mail address")
        typed = bool(password)
        if typed and len(password) < MIN_PASSWORD:
            raise GateError(f"a password needs at least {MIN_PASSWORD} characters")
        password = password or readable_password()
        users[name] = {
            "disabled": False,
            "displayname": display or name.capitalize(),
            "password": self._hash(password),
            "email": email,
            "groups": list(groups),
        }
        self._save_users(users)
        log.info("added %s (%s)", name, ", ".join(groups))
        if saved and not typed:
            write_private(self.gate / "secrets/passwords" / name, password + "\n")
            log.info(
                "first password: gate/secrets/passwords/%s (delete it once handed over)",
                name,
            )
        return password

    def remove_user(self, name: str) -> None:
        users = self._users()
        if name not in users:
            raise GateError(f"no user {name}")
        del users[name]
        if not users:
            raise GateError(
                "that is the only user; Authelia does not start without one"
            )
        self._save_users(users)
        (self.gate / "secrets/passwords" / name).unlink(missing_ok=True)
        log.info("removed %s", name)

    def add_test_users(self) -> None:
        saved = self.work / "gate-test-accounts.json"
        accounts = (
            json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {}
        )
        for name, groups in TEST_USERS:
            if name in self._users():
                continue
            email = f"{name}@example.org"
            password = self.add_user(name, groups, email, saved=False)
            accounts[name] = {"password": password, "email": email, "groups": groups}
            # After every account, so a failure loses no password.
            write_private(saved, json.dumps(accounts, indent=2) + "\n")
        log.info(
            "test accounts: %s (remove them with remove-user after the tests)", saved
        )

    # --- apps ----------------------------------------------------------------------------------------------------

    def apps(self) -> list[render_.App]:
        return render_.load_apps(self.gate)

    def _app(self, wanted: str) -> render_.App:
        for app in self.apps():
            if wanted in (app.id, app.client_id):
                return app
        raise GateError(f"no app '{wanted}' in gate/apps.yaml")

    def _new_client_secret(self, client_id: str) -> None:
        out = self.run(
            ["docker", "run", "--rm", "--network", "none", image("authelia")]
            + [
                "authelia",
                "crypto",
                "hash",
                "generate",
                "pbkdf2",
                "--variant",
                "sha512",
            ]
            + ["--random", "--random.length", "72", "--random.charset", "rfc3986"]
        )
        found = dict(
            re.findall(r"^(Random Password|Digest): (\S+)$", out, re.MULTILINE)
        )
        if set(found) != {"Random Password", "Digest"}:
            raise GateError("Authelia gave no client secret")
        folder = self.gate / "secrets/oidc"
        write_private(folder / f"{client_id}.secret", found["Random Password"] + "\n")
        write_private(folder / f"{client_id}.digest", found["Digest"] + "\n")

    def add_app(self, wanted: str, redirect: str = "") -> None:
        app = self._app(wanted)
        if redirect and (
            app.method != "oidc" or not render_.URL_PATH.fullmatch(redirect)
        ):
            raise GateError("--redirect is the callback /path of an OIDC app")
        if app.method == "headers":
            self._new_secret(self.gate / "secrets/gate_secret" / app.id)
            log.info(
                "%s mounts gate/secrets/gate_secret/%s read-only", app.name, app.id
            )
        elif app.method == "oidc":
            folder = self.gate / "secrets/oidc"
            if not (folder / f"{app.client_id}.secret").exists():
                self._new_client_secret(app.client_id)
            if redirect:
                write_private(folder / f"{app.client_id}.redirect", redirect + "\n")
            log.info(
                "%s mounts gate/secrets/oidc/%s.secret read-only",
                app.name,
                app.client_id,
            )
        else:
            log.info("%s has no sign-in of its own: it needs no secret", app.name)
            return
        log.info("then run: scripts/gate.sh up")

    def rotate(self, wanted: str) -> None:
        app = self._app(wanted)
        if app.method == "headers":
            self._new_secret(self.gate / "secrets/gate_secret" / app.id, replace=True)
        elif app.method == "oidc":
            self._new_client_secret(app.client_id)
        else:
            raise GateError(f"{app.name} has no secret")
        render_.render(self.gate, self.subnets())
        log.info("new secret for %s: recreate its container so it reads it", app.name)
        if app.method == "oidc":
            log.info("and run scripts/gate.sh up, which restarts Authelia")


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="settings, secrets, folders and the networks")
    init.add_argument(
        "--domain", default="", help="the household sub-domain, home.<domain>"
    )
    init.add_argument("--lan-subnet", default="", help="the router's address range")
    init.add_argument(
        "--bind", default="", help="the server's fixed home-network address"
    )
    init.add_argument("--email", default="", help="for the Let's Encrypt account")
    add = sub.add_parser("add-user", help="a person who may sign in")
    add.add_argument("name", nargs="?")
    add.add_argument("--group", action="append", default=[], choices=render_.GROUPS)
    add.add_argument("--email", default="")
    add.add_argument("--display-name", default="")
    add.add_argument(
        "--ask", action="store_true", help="type the password instead of generating one"
    )
    add.add_argument("--test", action="store_true", help="make the four test accounts")
    sub.add_parser("remove-user", help="take a person out").add_argument("name")
    app = sub.add_parser("add-app", help="make an app's secret")
    app.add_argument("app")
    app.add_argument("--redirect", default="", help="OIDC callback path of the app")
    sub.add_parser("rotate", help="a new secret for one app").add_argument("app")
    sub.add_parser("networks", help="make each app's missing Docker network")
    sub.add_parser("validate", help="check the rendered Authelia configuration")
    return parser.parse_args(argv)


def ask_password() -> str:
    first = getpass.getpass(f"password (at least {MIN_PASSWORD} characters): ")
    if getpass.getpass("again: ") != first:
        raise GateError("the two passwords differ")
    return first


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="gate: %(message)s")
    args = parse_args(sys.argv[1:] if argv is None else argv)
    admin = Admin()
    try:
        if args.command == "init":
            admin.init(args.domain, args.lan_subnet, args.bind, args.email)
        elif args.command == "add-user" and args.test:
            admin.add_test_users()
        elif args.command == "add-user":
            if not args.name:
                raise GateError("add-user needs a name (or --test)")
            password = ask_password() if args.ask else ""
            admin.add_user(
                args.name, args.group, args.email, args.display_name, password
            )
        elif args.command == "remove-user":
            admin.remove_user(args.name)
        elif args.command == "add-app":
            admin.add_app(args.app, args.redirect)
        elif args.command == "networks":
            admin.make_networks()
        elif args.command == "validate":
            admin.validate()
        else:
            admin.rotate(args.app)
    except (
        GateError,
        render_.RenderError,
        OSError,
        subprocess.TimeoutExpired,
        yaml.YAMLError,
    ) as err:
        log.error("%s", err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
