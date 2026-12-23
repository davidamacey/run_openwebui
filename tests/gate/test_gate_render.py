"""scripts/gate_render.py: what the gate's configuration says, and the inputs it refuses.

Addresses are from the documentation ranges (RFC 5737).
"""

from __future__ import annotations

import importlib.util
import ipaddress
import logging
import shutil
import stat
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "gate_render", ROOT / "scripts/gate_render.py"
)
render = importlib.util.module_from_spec(_spec)
sys.modules["gate_render"] = render
_spec.loader.exec_module(render)

LAN = "198.51.100.0/24"
ENV = {
    "GATE_DOMAIN": "home.example.org",
    "GATE_BIND_ADDR": "198.51.100.10",
    "GATE_LAN_SUBNET": LAN,
    "GATE_REMEMBER_ME": "1y",
    "GATE_ACME_STAGING": "true",
    "GATE_ACME_EMAIL": "owner@example.org",
}
HEADER_IDS = ("hearth", "opensuite", "opencutroom", "ring")
PASSWORD = "valkey-".ljust(48, "p")


def nets(**ranges: str) -> dict:
    return {k: [ipaddress.ip_network(v)] for k, v in ranges.items()}


DOCKER = nets(gate_hearth="203.0.113.0/24", oi_net="192.0.2.0/24")
# The gate's internal network, and Authelia's fixed place on it.
INTERNAL = "10.213.77.0/28"  # public-scan: ok
AUTHELIA_IP = "10.213.77.14"  # public-scan: ok
# A private range far wider than a home network.
WIDE_LAN = "10.0.0.0/8"  # public-scan: ok
WIDE_HOST = "10.0.0.5"  # public-scan: ok


def make_gate(tmp_path: Path, env: dict | None = None) -> Path:
    """A gate folder with the tracked templates, the example app list and every header app's secret."""
    gate = tmp_path / "gate"
    for part in ("traefik", "authelia"):
        shutil.copytree(ROOT / "gate" / part, gate / part)
    shutil.copy(ROOT / "gate/apps.example.yaml", gate / "apps.yaml")
    settings = {**ENV, **(env or {})}
    (gate / ".env").write_text("".join(f"{k}={v}\n" for k, v in settings.items()))
    for app_id in HEADER_IDS:
        write_secret(gate, app_id, f"{app_id}-".ljust(48, "x"))
    password = gate / "secrets/valkey_password"
    password.write_text(PASSWORD + "\n")
    password.chmod(0o600)
    return gate


def write_secret(gate: Path, app_id: str, value: str, mode: int = 0o600) -> Path:
    path = gate / "secrets/gate_secret" / app_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n")
    path.chmod(mode)
    return path


def edit_apps(gate: Path, change) -> None:
    data = yaml.safe_load((gate / "apps.yaml").read_text())
    change({a["name"]: a for a in data["apps"]}, data)
    (gate / "apps.yaml").write_text(yaml.safe_dump(data))


def rendered(gate: Path) -> tuple[dict, dict, str]:
    out = gate / ".rendered"
    return (
        yaml.safe_load((out / "traefik/routes.yaml").read_text())["http"],
        yaml.safe_load((out / "traefik/traefik.yaml").read_text()),
        (out / "authelia/configuration.yml").read_text(),
    )


# --- what it renders ---------------------------------------------------------------------------------------------


def test_every_app_router_asks_authelia_first_and_uses_the_wildcard_certificate(
    tmp_path,
):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    http, _, _ = rendered(gate)
    for name, router in http["routers"].items():
        assert router["entryPoints"] == ["websecure"], name
        assert router["tls"] == {
            "certResolver": "le",
            "domains": [{"main": "home.example.org", "sans": ["*.home.example.org"]}],
        }
        if name != "auth":
            # Only the removal of client headers may come before the sign-in check.
            chain = [m for m in router["middlewares"] if m != "strip-client-headers"]
            assert chain[0] == "authelia", name
    assert http["routers"]["auth"]["middlewares"] == [
        "strip-client-headers",
        "secure-headers",
    ]
    forward = http["middlewares"]["authelia"]["forwardAuth"]
    # By address: a name could be answered by any container on any network Traefik is on.
    assert forward["address"] == f"http://{AUTHELIA_IP}:9091/api/authz/forward-auth"
    assert http["services"]["auth"]["loadBalancer"]["servers"] == [
        {"url": f"http://{AUTHELIA_IP}:9091"}
    ]
    assert forward["authResponseHeaders"] == [
        "Remote-User",
        "Remote-Groups",
        "Remote-Email",
        "Remote-Name",
    ]


def test_each_header_app_gets_its_own_secret_and_no_other_route_gets_one(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    http, _, _ = rendered(gate)
    chains = {name: r["middlewares"] for name, r in http["routers"].items()}
    assert chains["hearth"] == ["authelia", "gate-secret-hearth", "secure-headers"]
    assert chains["ring"] == ["authelia", "gate-secret-ring", "secure-headers"]
    for name in ("transcribe", "photos", "audio", "speakers", "whoami"):
        assert chains[name] == ["strip-client-headers", "authelia", "secure-headers"], (
            name
        )
    headers = http["middlewares"]["gate-secret-ring"]["headers"]
    assert headers["customRequestHeaders"] == {
        "X-Gate-Secret": "ring-".ljust(48, "x"),
        "X-OpenTranscribe-Proxy-Secret": "",
    }


@pytest.mark.parametrize(
    ("name", "app_id"), [("hearth", "hearth"), ("suite", "opensuite")]
)
def test_a_headers_app_gets_its_secret_in_place_of_whatever_the_client_sent(
    tmp_path, name, app_id
):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    http, _, _ = rendered(gate)
    chain = http["routers"][name]["middlewares"]
    assert chain == ["authelia", f"gate-secret-{app_id}", "secure-headers"]
    headers = http["middlewares"][f"gate-secret-{app_id}"]["headers"][
        "customRequestHeaders"
    ]
    # The app's own secret replaces a client's value; every other secret header is removed.
    assert headers == {
        "X-Gate-Secret": f"{app_id}-".ljust(48, "x"),
        "X-OpenTranscribe-Proxy-Secret": "",
    }


def test_a_route_without_a_secret_drops_identity_and_secret_headers_a_client_sent(
    tmp_path,
):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    http, _, _ = rendered(gate)
    strip = http["middlewares"]["strip-client-headers"]["headers"][
        "customRequestHeaders"
    ]
    # Traefik removes a header whose configured value is empty.
    assert strip == dict.fromkeys(
        [
            "Remote-User",
            "Remote-Groups",
            "Remote-Email",
            "Remote-Name",
            "X-Gate-Secret",
            "X-OpenTranscribe-Proxy-Secret",
        ],
        "",
    )
    for name, router in http["routers"].items():
        chain = router["middlewares"]
        carries = any(m.startswith("gate-secret-") for m in chain)
        assert ("strip-client-headers" in chain) is not carries, name
        if not carries:
            # Before authelia, so Authelia's own answer is not removed.
            assert chain[0] == "strip-client-headers", name


def test_traefik_joins_one_network_per_app_under_the_gates_names(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    override = yaml.safe_load((gate / ".rendered/compose.networks.yaml").read_text())
    apps = yaml.safe_load((gate / "apps.yaml").read_text())["apps"]
    hosts = {f"gate_{a['id']}": a["name"] for a in apps}
    assert len(hosts) == len(apps) > 1
    # An app's calls to the gate from its own container reach Traefik under the certificate's names, and Traefik
    # carries no other app's name on that network.
    assert override["services"]["traefik"]["networks"] == {
        network: {"aliases": ["auth.home.example.org", f"{name}.home.example.org"]}
        for network, name in hosts.items()
    }
    external = {k: v for k, v in override["networks"].items() if k != "internal"}
    assert external == {
        network: {"name": network, "external": True} for network in hosts
    }
    assert set(override) == {"services", "networks"}


@pytest.mark.parametrize(
    ("env", "subnet", "pool", "address"),
    [
        ({}, INTERNAL, "10.213.77.0/29", AUTHELIA_IP),  # public-scan: ok
        (
            {"GATE_INTERNAL_SUBNET": "10.99.0.0/24"},  # public-scan: ok
            "10.99.0.0/24",  # public-scan: ok
            "10.99.0.0/25",  # public-scan: ok
            "10.99.0.254",  # public-scan: ok
        ),
    ],
)
def test_authelia_has_a_fixed_address_no_other_container_is_handed(
    tmp_path, env, subnet, pool, address
):
    gate = make_gate(tmp_path, env)
    render.render(gate, DOCKER)
    override = yaml.safe_load((gate / ".rendered/compose.networks.yaml").read_text())
    assert override["services"]["authelia"] == {
        "networks": {"internal": {"ipv4_address": address}}
    }
    assert override["networks"]["internal"] == {
        "ipam": {"config": [{"subnet": subnet, "ip_range": pool}]}
    }
    assert ipaddress.ip_address(address) not in ipaddress.ip_network(pool)
    forward = rendered(gate)[0]["middlewares"]["authelia"]["forwardAuth"]
    assert forward["address"].startswith(f"http://{address}:9091/")


def test_the_gates_own_internal_network_does_not_count_as_a_clash(tmp_path):
    docker = DOCKER | nets(**{"hearth-gate_internal": INTERNAL})
    assert render.render(make_gate(tmp_path), docker)


@pytest.mark.parametrize(
    ("staging", "oidc", "warned"),
    [("true", True, True), ("false", True, False), ("true", False, False)],
)
def test_staging_certificates_with_an_openid_connect_app_are_warned_about(
    tmp_path, caplog, staging, oidc, warned
):
    gate = make_gate(tmp_path, {"GATE_ACME_STAGING": staging})

    def drop_oidc(by_name, data):
        data["apps"] = [a for a in data["apps"] if a["method"] != "oidc"]

    if not oidc:
        edit_apps(gate, drop_oidc)
    render.render(gate, DOCKER)
    found = [r for r in caplog.records if "production certificate" in r.getMessage()]
    assert bool(found) is warned
    if warned:
        assert "transcribe" in found[0].getMessage()
        assert found[0].levelno == logging.WARNING


def test_a_remembered_device_is_not_signed_out_for_being_idle(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    cookie = yaml.safe_load(rendered(gate)[2])["session"]["cookies"][0]
    assert cookie["inactivity"] == cookie["remember_me"] == "1y"
    # A session that is not remembered still ends after a day.
    assert cookie["expiration"] == "1d"


def test_valkey_asks_for_the_password_from_its_secret_file(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    conf = gate / ".rendered/valkey/valkey.conf"
    lines = conf.read_text().splitlines()
    assert f'requirepass "{PASSWORD}"' in lines
    assert (
        "protected-mode yes" in lines
        and "appendonly yes" in lines
        and "dir /data" in lines
    )
    assert stat.S_IMODE(conf.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    ("value", "match"), [(None, "valkey_password"), ("short", "32")]
)
def test_a_missing_or_short_valkey_password_is_refused(tmp_path, value, match):
    gate = make_gate(tmp_path)
    path = gate / "secrets/valkey_password"
    if value is None:
        path.unlink()
    else:
        path.write_text(value)
    assert refused(gate, match)


def test_authelia_admits_only_home_and_only_the_listed_groups(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    _, _, text = rendered(gate)
    config = yaml.safe_load(text)
    assert config["definitions"]["network"] == {"home": [LAN]}
    control = config["access_control"]
    assert control["default_policy"] == "deny"
    rules = {r["domain"].split(".")[0]: r for r in control["rules"]}
    assert all(
        r["networks"] == ["home"] and r["policy"] == "one_factor"
        for r in rules.values()
    )
    kids = [name for name, r in rules.items() if ["group:Kids"] in r["subject"]]
    assert kids == ["hearth"]
    assert rules["whoami"]["subject"] == [["group:Admins"]]
    cookie = config["session"]["cookies"][0]
    assert cookie["domain"] == "home.example.org" and cookie["remember_me"] == "1y"
    assert cookie["authelia_url"] == "https://auth.home.example.org"
    assert "identity_providers" not in config


def test_authelia_does_not_try_to_write_its_own_healthcheck_file(tmp_path):
    # The root is read-only, and Authelia treats the failed write as fatal at startup.
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    assert yaml.safe_load(rendered(gate)[2])["server"]["disable_healthcheck"] is True


def test_the_oidc_client_appears_once_its_secret_and_callback_path_exist(tmp_path):
    gate = make_gate(tmp_path)
    oidc = gate / "secrets/oidc"
    oidc.mkdir(parents=True)
    (oidc / "openprocessor.digest").write_text("$pbkdf2-sha512$310000$abc$def\n")
    render.render(gate, DOCKER)
    assert "identity_providers" not in rendered(gate)[2]  # no callback path yet

    (oidc / "openprocessor.redirect").write_text("/api/auth/oidc/callback\n")
    render.render(gate, DOCKER)
    text = rendered(gate)[2]
    assert (
        '{{ secret "/run/secrets/oidc_jwks.pem" | mindent 10 "|" | msquote }}' in text
    )
    provider = yaml.safe_load(
        "".join(x for x in text.splitlines(keepends=True) if "{{" not in x)
    )["identity_providers"]["oidc"]
    (client,) = provider["clients"]
    assert client["client_secret"] == "$pbkdf2-sha512$310000$abc$def"
    assert client["redirect_uris"] == [
        "https://photos.home.example.org/api/auth/oidc/callback"
    ]
    assert client["consent_mode"] == "implicit" and client["require_pkce"] is True
    assert client.get("public") is None
    policy = provider["authorization_policies"][client["authorization_policy"]]
    assert policy["default_policy"] == "deny"
    assert policy["rules"][0]["networks"] == ["home"]


def oidc_provider(gate: Path) -> dict:
    """The rendered OIDC provider, without the lines Authelia's own template filter fills in."""
    lines = rendered(gate)[2].splitlines(keepends=True)
    return yaml.safe_load("".join(x for x in lines if "{{" not in x))[
        "identity_providers"
    ]["oidc"]


def test_opentranscribe_signs_in_against_the_gate_as_a_family_client(tmp_path):
    gate = make_gate(tmp_path)
    oidc = gate / "secrets/oidc"
    oidc.mkdir(parents=True)
    (oidc / "opentranscribe.digest").write_text("$pbkdf2-sha512$310000$abc$def\n")
    render.render(gate, DOCKER)
    provider = oidc_provider(gate)
    (client,) = provider["clients"]
    assert client == {
        "client_id": "opentranscribe",
        "client_name": "OpenTranscribe",
        "client_secret": "$pbkdf2-sha512$310000$abc$def",
        # OpenTranscribe's redirect URI is its sign-in page, not an API route.
        "redirect_uris": ["https://transcribe.home.example.org/login"],
        "scopes": ["openid", "email", "profile", "groups"],
        "authorization_policy": "family_lan",
        "consent_mode": "implicit",
        "claims_policy": "household",
        "require_pkce": True,
        "pkce_challenge_method": "S256",
        # It sends its secret in the token request's body; Authelia's default is the Authorization header.
        "token_endpoint_auth_method": "client_secret_post",
    }
    (rule,) = provider["authorization_policies"]["family_lan"]["rules"]
    assert rule["subject"] == [["group:Family"]] and rule["networks"] == ["home"]


def test_staging_and_production_certificates_are_kept_apart(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    acme = rendered(gate)[1]["certificatesResolvers"]["le"]["acme"]
    assert (
        "staging" in acme["caServer"] and acme["storage"] == "/data/acme-staging.json"
    )
    env = gate / ".env"
    env.write_text(
        env.read_text().replace("GATE_ACME_STAGING=true", "GATE_ACME_STAGING=false")
    )
    render.render(gate, DOCKER)
    acme = rendered(gate)[1]["certificatesResolvers"]["le"]["acme"]
    assert "staging" not in acme["caServer"] and acme["storage"] == "/data/acme.json"


def test_no_client_header_is_trusted_by_the_entry_points(tmp_path):
    gate = make_gate(tmp_path)
    render.render(gate, DOCKER)
    static = rendered(gate)[1]
    for name in ("web", "websecure"):
        point = static["entryPoints"][name]
        assert "forwardedHeaders" not in point and "proxyProtocol" not in point
        assert point["http"]["aliasHeadersStrategy"] == "delete"
    assert "docker" not in static["providers"]


def test_rendered_files_are_private_and_nothing_secret_is_logged(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    gate = make_gate(tmp_path)
    for path in render.render(gate, DOCKER):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "hearth-xxx" not in caplog.text


# --- what it refuses ---------------------------------------------------------------------------------------------


def refused(gate: Path, match: str, docker: dict | None = None) -> bool:
    with pytest.raises(render.RenderError, match=match):
        render.render(gate, DOCKER if docker is None else docker)
    return not (gate / ".rendered").exists()  # a refusal writes nothing


@pytest.mark.parametrize(
    ("docker", "match"),
    [
        (nets(oi_net="192.0.2.0/24", other="198.51.100.128/25"), "other"),
        (nets(gate_hearth="198.51.100.0/28"), "gate_hearth"),
    ],
)
def test_a_lan_range_that_overlaps_a_docker_network_is_refused(tmp_path, docker, match):
    assert refused(make_gate(tmp_path), match, docker)


def test_an_internal_range_another_docker_network_uses_is_refused(tmp_path):
    docker = DOCKER | nets(vpn_net=INTERNAL)
    assert refused(make_gate(tmp_path), "GATE_INTERNAL_SUBNET.*vpn_net", docker)


def test_an_internal_range_inside_the_home_network_is_refused(tmp_path):
    env = {"GATE_INTERNAL_SUBNET": "198.51.100.64/28"}
    assert refused(make_gate(tmp_path, env), "GATE_INTERNAL_SUBNET.*GATE_LAN_SUBNET")


@pytest.mark.parametrize(
    ("env", "match"),
    [
        ({"GATE_LAN_SUBNET": WIDE_LAN, "GATE_BIND_ADDR": WIDE_HOST}, "wider"),
        ({"GATE_LAN_SUBNET": "0.0.0.0/0"}, "private"),
        ({"GATE_BIND_ADDR": "0.0.0.0"}, "GATE_BIND_ADDR"),
        ({"GATE_BIND_ADDR": "192.0.2.7"}, "GATE_BIND_ADDR"),
        ({"GATE_DOMAIN": "home.example.org`) || Host(`x"}, "GATE_DOMAIN"),
        ({"GATE_REMEMBER_ME": "forever"}, "GATE_REMEMBER_ME"),
        ({"GATE_ACME_STAGING": "False"}, "GATE_ACME_STAGING"),
        ({"GATE_ACME_EMAIL": "nobody"}, "GATE_ACME_EMAIL"),
        ({"GATE_INTERNAL_SUBNET": "here"}, "not valid"),
        ({"GATE_INTERNAL_SUBNET": "8.8.8.0/28"}, "GATE_INTERNAL_SUBNET"),
        ({"GATE_INTERNAL_SUBNET": "10.99.0.0/29"}, "/28"),  # public-scan: ok
        ({"GATE_INTERNAL_SUBNET": "10.99.0.0/12"}, "not valid"),  # public-scan: ok
        ({"GATE_INTERNAL_SUBNET": WIDE_LAN}, "/16"),
    ],
)
def test_unsafe_or_malformed_settings_are_refused(tmp_path, env, match):
    assert refused(make_gate(tmp_path, env), match)


def test_a_header_app_without_its_secret_file_is_refused(tmp_path):
    gate = make_gate(tmp_path)
    (gate / "secrets/gate_secret/opencutroom").unlink()
    assert refused(gate, "opencutroom")


@pytest.mark.parametrize(
    ("value", "mode", "match"),
    [
        ("short", 0o600, "32"),
        ("", 0o600, "32"),
        ("x" * 48, 0o644, "600"),
        ("has a space " + "x" * 40, 0o600, "characters"),
        ("hearth-".ljust(48, "x"), 0o600, "same secret"),
    ],
)
def test_a_weak_or_shared_secret_is_refused(tmp_path, value, mode, match):
    gate = make_gate(tmp_path)
    write_secret(gate, "ring", value, mode)
    assert refused(gate, match)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (
            lambda a, _: a["whoami"].update(
                method="headers", secret_header="X-Gate-Secret"
            ),
            "whoami",
        ),
        (
            lambda a, _: a["audio"].update(
                upstream="http://hearth-gate-whoami:8080",
                method="headers",
                secret_header="X-Gate-Secret",
            ),
            "whoami",
        ),
        (lambda a, _: a["hearth"].pop("secret_header"), "secret_header"),
        (
            lambda a, _: a["audio"].update(secret_header="X-Gate-Secret"),
            "secret_header",
        ),
        # An app list from before this key was dropped is refused, not half read.
        (lambda a, _: a["hearth"].update(secret_on_main=False), "secret_on_main"),
        (
            lambda a, _: a["audio"].update(
                paths=[{"prefix": "/x", "upstream": "http://a:1", "secret": True}]
            ),
            "paths",
        ),
        (lambda a, _: a["audio"].update(group=["Family"]), "unknown key"),
        (lambda a, _: a["hearth"].update(secret_header="Remote-User"), "secret_header"),
        (lambda a, _: a["audio"].update(groups=[]), "groups"),
        (lambda a, _: a["audio"].update(groups=["Everyone"]), "groups"),
        (lambda a, _: a["audio"].update(method="bypass"), "method"),
        (
            lambda a, _: a["transcribe"].update(token_auth_method="none"),
            "token_auth_method",
        ),
        (lambda a, _: a["audio"].update(name="auth"), "auth"),
        (lambda a, _: a["audio"].update(name="suite"), "twice"),
        (lambda a, _: a["ring"].update(id="hearth"), "twice"),
        (lambda a, _: a["audio"].update(id="../x"), "id"),
        (lambda a, _: a["audio"].update(upstream="http://a:1/`)"), "upstream"),
        (
            lambda a, _: a["photos"].update(redirect_path="https://evil.example.org/"),
            "redirect_path",
        ),
        (lambda a, _: a["audio"].pop("upstream"), "upstream"),
        (lambda a, d: d.update(apps=[]), "apps"),
    ],
)
def test_a_bad_app_list_is_refused(tmp_path, change, match):
    gate = make_gate(tmp_path)
    edit_apps(gate, change)
    assert refused(gate, match)


def test_a_missing_env_file_is_refused(tmp_path):
    gate = make_gate(tmp_path)
    (gate / ".env").unlink()
    assert refused(gate, "init")
