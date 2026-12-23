"""scripts/gate.py: init, people, app secrets. Docker, openssl and Authelia's hashing are faked."""

from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import stat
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
gate_admin = load("gate")

LAN, BIND = "198.51.100.0/24", "198.51.100.10"


class Docker:
    """The Docker networks, and the commands the tool runs."""

    def __init__(self):
        self.networks = {"bridge": "192.0.2.0/24"}
        # What `docker network inspect` says beyond the range.
        self.details: dict[str, dict] = {}
        self.calls: list[list[str]] = []
        self.hashed: list[str] = []
        self.random = 0
        self.config_error = ""

    def run(self, command: list[str], stdin: str = "") -> str:
        self.calls.append(command)
        text = " ".join(command)
        if command[-3:] == ["authelia", "config", "validate"]:
            if self.config_error:
                raise gate_admin.GateError(
                    "docker run failed (exit 1)", self.config_error
                )
            return "Configuration parsed and loaded successfully without errors."
        if command[0] == "openssl":
            return "-----fake key-----\n"
        if command[:3] == ["docker", "network", "create"]:
            assert command[-1] not in self.networks, "Docker refuses a second one"
            self.networks[command[-1]] = f"203.0.113.{16 * len(self.networks)}/28"
            label = command[command.index("--label") + 1].split("=", 1)
            self.details[command[-1]] = {
                "Driver": "bridge",
                "Internal": "--internal" in command,
                "Labels": dict([label]),
            }
            return ""
        if command[:3] == ["docker", "network", "inspect"]:
            name = command[-1]
            return json.dumps([{"Name": name, **self.details[name]}])
        if "argon2" in text:
            self.hashed.append(stdin.rstrip("\n"))
            return f"Digest: $argon2id$v=19$fake{len(self.hashed)}\n"
        if "pbkdf2" in text:
            self.random += 1
            return f"Random Password: oidc-secret-{self.random:040d}\nDigest: $pbkdf2-sha512$fake{self.random}\n"
        raise AssertionError(text)

    def subnets(self) -> dict:
        import ipaddress

        return {k: [ipaddress.ip_network(v)] for k, v in self.networks.items()}


@pytest.fixture
def tool(tmp_path):
    gate = tmp_path / "gate"
    for part in ("traefik", "authelia"):
        shutil.copytree(ROOT / "gate" / part, gate / part)
    shutil.copy(ROOT / "gate/apps.example.yaml", gate / "apps.example.yaml")
    docker = Docker()
    admin = gate_admin.Admin(
        gate, run=docker.run, subnets=docker.subnets, work=tmp_path / "work"
    )
    admin.docker = docker
    return admin


def init(admin, **changes):
    settings = {
        "domain": "Home.Example.org",
        "lan": LAN,
        "bind": BIND,
        "email": "owner@example.org",
    }
    admin.init(**{**settings, **changes})


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def users(admin) -> dict:
    return yaml.safe_load(admin.users_file.read_text())["users"]


# --- init --------------------------------------------------------------------------------------------------------


def test_init_writes_private_settings_and_secrets_that_render(tool):
    init(tool)
    env = dict(
        line.split("=", 1)
        for line in (tool.gate / ".env").read_text().splitlines()
        if "=" in line
    )
    assert env["GATE_DOMAIN"] == "home.example.org"
    assert env["GATE_ACME_STAGING"] == "true" and env["GATE_REMEMBER_ME"] == "1y"
    assert mode(tool.gate / ".env") == 0o600
    secrets = tool.gate / "secrets"
    assert mode(secrets) == 0o700
    values = []
    for name in (
        "session_secret",
        "storage_key",
        "reset_jwt_secret",
        "oidc_hmac_secret",
        "valkey_password",
    ):
        values.append((secrets / name).read_text().strip())
    for name in ("hearth", "opensuite", "opencutroom", "ring"):
        values.append((secrets / "gate_secret" / name).read_text().strip())
    assert len(set(values)) == len(values) and all(len(v) >= 48 for v in values)
    assert all(mode(p) == 0o600 for p in secrets.rglob("*") if p.is_file())
    assert not (secrets / "cf_dns_token").exists(), "the owner makes that one"
    for folder in ("data/authelia", "data/acme", "data/valkey"):
        assert (tool.gate / folder).is_dir(), (
            "made before the first up, so Docker does not"
        )
    assert (tool.gate / "apps.yaml").exists()
    render.render(tool.gate, tool.docker.subnets())


def created(tool) -> list[list[str]]:
    return [c for c in tool.docker.calls if c[:3] == ["docker", "network", "create"]]


def app_networks(tool) -> set[str]:
    apps = yaml.safe_load((tool.gate / "apps.yaml").read_text())["apps"]
    return {f"gate_{a['id']}" for a in apps}


def test_init_makes_one_internal_labelled_network_per_app(tool):
    init(tool)
    assert {c[-1] for c in created(tool)} == app_networks(tool)
    for command in created(tool):
        app_id = command[-1].removeprefix("gate_")
        assert command[3:-1] == ["--internal", "--label", f"hearth.gate.app={app_id}"]


def test_networks_makes_only_what_is_missing(tool):
    init(tool)
    before = len(created(tool))
    tool.make_networks()
    assert len(created(tool)) == before
    data = yaml.safe_load((tool.gate / "apps.yaml").read_text())
    data["apps"].append(
        {
            "name": "notes",
            "id": "notes",
            "upstream": "http://notes-web:8080",
            "method": "gate",
            "groups": ["Family"],
        }
    )
    (tool.gate / "apps.yaml").write_text(yaml.safe_dump(data))
    tool.make_networks()
    assert [c[-1] for c in created(tool)[before:]] == ["gate_notes"]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"Internal": False}, "not internal"),
        ({"Driver": "macvlan"}, "driver is macvlan"),
        ({"Labels": {}}, "hearth.gate.app=hearth"),
        ({"Labels": None}, "hearth.gate.app=hearth"),
        ({"Labels": {"hearth.gate.app": "ring"}}, "hearth.gate.app=hearth"),
    ],
)
def test_a_network_somebody_else_made_is_refused(tool, change, why):
    init(tool)
    tool.docker.details["gate_hearth"].update(change)
    tool.docker.calls.clear()
    with pytest.raises(gate_admin.GateError, match=why) as refusal:
        tool.make_networks()
    assert "gate_hearth" in str(refusal.value)
    assert "docker network rm gate_hearth" in str(refusal.value)
    assert not created(tool)


def test_init_again_keeps_every_secret_and_repairs_the_networks(tool):
    init(tool)
    before = {
        p: p.read_text() for p in (tool.gate / "secrets").rglob("*") if p.is_file()
    }
    del tool.docker.networks["gate_hearth"]
    tool.init()
    assert {p: p.read_text() for p in before} == before
    assert "gate_hearth" in tool.docker.networks
    with pytest.raises(gate_admin.GateError, match="edit gate/.env"):
        init(tool, domain="other.example.org")


def test_init_refuses_a_bad_network_before_it_writes_anything(tool):
    tool.docker.networks["clash"] = "198.51.100.64/26"
    with pytest.raises(render.RenderError, match="clash"):
        init(tool)
    assert not (tool.gate / ".env").exists() and not (tool.gate / "secrets").exists()
    assert not created(tool)


def test_the_first_init_needs_every_setting(tool):
    with pytest.raises(gate_admin.GateError, match="--domain"):
        tool.init(lan=LAN, bind=BIND, email="owner@example.org")


# --- people ------------------------------------------------------------------------------------------------------


def test_add_user_hashes_the_password_and_saves_it_for_the_owner_only(tool, caplog):
    caplog.set_level(logging.DEBUG)
    init(tool)
    tool.add_user("alex", ["Family", "Admins"], "Alex@Example.org")
    entry = users(tool)["alex"]
    saved = tool.gate / "secrets/passwords/alex"
    password = saved.read_text().strip()
    assert entry["email"] == "alex@example.org" and entry["displayname"] == "Alex"
    assert entry["groups"] == ["Family", "Admins"] and entry["disabled"] is False
    assert entry["password"].startswith("$argon2id$")
    assert tool.docker.hashed == [password] and len(password) >= 20
    assert mode(saved) == 0o600 and mode(tool.users_file) == 0o600
    assert password not in caplog.text
    assert not any(password in arg for call in tool.docker.calls for arg in call)
    hashing = next(c for c in tool.docker.calls if "argon2" in " ".join(c))
    assert (
        "--network" in hashing and "none" in hashing and "@sha256:" in " ".join(hashing)
    )
    # The script hashes what it reads from standard input.
    assert "IFS= read -r p" in hashing[-1] and '--password "$p"' in hashing[-1]


def test_a_typed_password_is_not_saved(tool):
    init(tool)
    tool.add_user("sam", ["Kids"], "sam@example.org", password="correct horse battery")
    assert not (tool.gate / "secrets/passwords/sam").exists()
    with pytest.raises(gate_admin.GateError, match="12"):
        tool.add_user("kim", ["Kids"], "kim@example.org", password="short")


@pytest.mark.parametrize(
    ("args", "match"),
    [
        (("alex", ["Family"], "other@example.org"), "exists"),
        (("alex2", ["Family"], "ALEX@example.org"), "e-mail"),
        (("Bad Name", ["Family"], "b@example.org"), "name"),
        (("bo", ["Family"], ""), "e-mail"),
        (("bo", [], "bo@example.org"), "group"),
        (("bo", ["Parents"], "bo@example.org"), "group"),
    ],
)
def test_add_user_refuses(tool, args, match):
    init(tool)
    tool.add_user("alex", ["Family"], "alex@example.org")
    with pytest.raises(gate_admin.GateError, match=match):
        tool.add_user(*args)
    assert list(users(tool)) == ["alex"]


def test_remove_user_takes_the_person_and_their_saved_password(tool):
    init(tool)
    tool.add_user("alex", ["Family"], "alex@example.org")
    tool.add_user("sam", ["Kids"], "sam@example.org")
    tool.remove_user("alex")
    assert list(users(tool)) == ["sam"]
    assert not (tool.gate / "secrets/passwords/alex").exists()
    with pytest.raises(gate_admin.GateError, match="no user"):
        tool.remove_user("alex")


def test_test_accounts_are_made_once_and_saved_outside_the_gate(tool):
    init(tool)
    tool.add_test_users()
    tool.add_test_users()
    saved = tool.work / "gate-test-accounts.json"
    accounts = json.loads(saved.read_text())
    assert {n: a["groups"] for n, a in accounts.items()} == {
        "t-family": ["Family"],
        "t-family2": ["Family"],
        "t-kid": ["Kids"],
        "t-admin": ["Family", "Admins"],
    }
    assert mode(saved) == 0o600 and set(users(tool)) == set(accounts)
    assert [a["password"] for a in accounts.values()] == tool.docker.hashed
    assert not list((tool.gate / "secrets/passwords").iterdir())


# --- the configuration check --------------------------------------------------------------------------------------


def test_validate_runs_authelias_own_check_offline_on_the_rendered_file(tool):
    init(tool)
    render.render(tool.gate, tool.docker.subnets())
    tool.validate()
    command = tool.docker.calls[-1]
    text = " ".join(command)
    assert command[:3] == ["docker", "run", "--rm"] and "--network none" in text
    assert command[-3:] == ["authelia", "config", "validate"] and "@sha256:" in text
    assert f"{tool.gate}/.rendered/authelia:/config:ro" in command
    assert (
        f"{tool.gate}/secrets/valkey_password:/run/secrets/valkey_password:ro"
        in command
    )
    assert (
        "AUTHELIA_SESSION_REDIS_PASSWORD_FILE=/run/secrets/valkey_password" in command
    )
    assert "X_AUTHELIA_CONFIG_FILTERS=template" in command


def test_validate_refuses_a_bad_configuration_and_shows_why(tool, caplog):
    init(tool)
    render.render(tool.gate, tool.docker.subnets())
    tool.docker.config_error = " - configuration key not expected: session.remember_mee"
    with pytest.raises(gate_admin.GateError, match="not valid"):
        tool.validate()
    assert "remember_mee" in caplog.text


def test_validate_starts_nothing_when_a_secret_file_is_missing(tool):
    init(tool)
    render.render(tool.gate, tool.docker.subnets())
    (tool.gate / "secrets/storage_key").unlink()
    before = len(tool.docker.calls)
    with pytest.raises(gate_admin.GateError, match="storage_key"):
        tool.validate()
    assert len(tool.docker.calls) == before, (
        "Docker would make a root-owned folder in its place"
    )


# --- apps --------------------------------------------------------------------------------------------------------


def test_add_app_makes_the_oidc_client_secret_and_keeps_it(tool, caplog):
    caplog.set_level(logging.INFO)
    init(tool)
    tool.add_app("openprocessor", redirect="/api/auth/oidc/callback")
    oidc = tool.gate / "secrets/oidc"
    secret = (oidc / "openprocessor.secret").read_text()
    assert (oidc / "openprocessor.digest").read_text().startswith("$pbkdf2-sha512$")
    assert (oidc / "openprocessor.redirect").read_text() == "/api/auth/oidc/callback\n"
    assert all(mode(p) == 0o600 for p in oidc.iterdir())
    assert secret.strip() not in caplog.text and "openprocessor.secret" in caplog.text
    tool.add_app("openprocessor")
    assert (oidc / "openprocessor.secret").read_text() == secret
    render.render(tool.gate, tool.docker.subnets())
    assert (
        "openprocessor"
        in (tool.gate / ".rendered/authelia/configuration.yml").read_text()
    )


def test_add_app_makes_opentranscribes_client_secret_without_a_redirect_flag(tool):
    init(tool)
    tool.add_app("opentranscribe")
    oidc = tool.gate / "secrets/oidc"
    assert {p.name for p in oidc.iterdir()} == {
        "opentranscribe.secret",
        "opentranscribe.digest",
    }
    assert not (tool.gate / "secrets/gate_secret/opentranscribe").exists()
    render.render(tool.gate, tool.docker.subnets())
    text = (tool.gate / ".rendered/authelia/configuration.yml").read_text()
    assert "https://transcribe.home.example.org/login" in text


def test_add_app_refuses_an_unknown_app_or_a_bad_redirect(tool):
    init(tool)
    with pytest.raises(gate_admin.GateError, match="apps.yaml"):
        tool.add_app("nothing")
    with pytest.raises(gate_admin.GateError, match="redirect"):
        tool.add_app("openprocessor", redirect="https://evil.example.org/cb")


def test_rotate_changes_one_apps_secret_and_renders_it(tool, caplog):
    caplog.set_level(logging.INFO)
    init(tool)
    folder = tool.gate / "secrets/gate_secret"
    before = {p.name: p.read_text() for p in folder.iterdir()}
    tool.rotate("ring")
    after = {p.name: p.read_text() for p in folder.iterdir()}
    assert after["ring"] != before["ring"]
    assert {k: v for k, v in after.items() if k != "ring"} == {
        k: v for k, v in before.items() if k != "ring"
    }
    assert (
        after["ring"].strip()
        in (tool.gate / ".rendered/traefik/routes.yaml").read_text()
    )
    assert "recreate" in caplog.text and after["ring"].strip() not in caplog.text
    with pytest.raises(gate_admin.GateError, match="no secret"):
        tool.rotate("openaudio")
