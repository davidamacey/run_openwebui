"""scripts/edge_cloudflare.py against a fake Cloudflare client: what it creates, keeps and refuses."""

from __future__ import annotations

import importlib.util
import stat
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
_spec = importlib.util.spec_from_file_location(
    "edge_cloudflare", ROOT / "scripts/edge_cloudflare.py"
)
ec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ec)

HOST = "ntfy.example.org"
NEW_ID = "new-tunnel-id"


class Fake:
    def __init__(
        self,
        tunnels=(),
        records=(),
        rules=None,
        token_status="active",
        zone_status="active",
    ):
        self.calls: list[tuple] = []
        self.tunnels = [NS(**t) for t in tunnels]
        self.records = [NS(**r) for r in records]
        self.rules = rules
        fake = self

        class Cloudflared:
            token = NS(
                get=lambda tid, account_id: (
                    fake._log("token.get", tid) or "connector-token"
                )
            )
            configurations = NS(
                update=lambda tid, account_id, config: fake._log("route", tid, config)
            )
            connections = NS(
                delete=lambda tid, account_id: fake._log("connections.delete", tid)
            )

            @staticmethod
            def list(account_id, is_deleted):
                return list(fake.tunnels)

            @staticmethod
            def create(account_id, name, config_src):
                fake._log("tunnel.create", name, config_src)
                return NS(id=NEW_ID)

            @staticmethod
            def delete(tid, account_id):
                fake._log("tunnel.delete", tid)

        def phases_get(phase, zone_id):
            if fake.rules is None:
                raise ec.cloudflare.NotFoundError.__new__(ec.cloudflare.NotFoundError)
            return NS(
                rules=[
                    NS(model_dump=lambda exclude_none, r=r: dict(r)) for r in fake.rules
                ]
            )

        self.user = NS(tokens=NS(verify=lambda: NS(status=token_status)))
        self.zones = NS(
            list=lambda name: [NS(id="zone", status=zone_status, account=NS(id="acct"))]
        )
        self.zero_trust = NS(tunnels=NS(cloudflared=Cloudflared))
        self.dns = NS(
            records=NS(
                list=lambda zone_id, name: [
                    r for r in fake.records if r.name == name["exact"]
                ],
                delete=lambda rid, zone_id: fake._log("dns.delete", rid),
                create=lambda **kw: fake._log("dns.create", kw),
            )
        )
        self.rulesets = NS(
            phases=NS(
                get=phases_get,
                update=lambda phase, zone_id, rules: fake._log("rules", phase, rules),
            )
        )

    def _log(self, *call):
        self.calls.append(call)

    def named(self, name):
        return [c for c in self.calls if c[0] == name]


def run(fake, tmp_path, **kw):
    setup = ec.Setup(
        fake,
        HOST,
        dry_run=kw.pop("dry_run", False),
        token_file=tmp_path / "tunnel_token",
    )
    setup.run(**kw)
    return tmp_path / "tunnel_token"


def test_a_fresh_account_gets_tunnel_route_dns_and_cache_rule(tmp_path):
    fake = Fake()
    token = run(fake, tmp_path)
    assert fake.named("tunnel.create") == [("tunnel.create", "home", "cloudflare")]
    (route,) = fake.named("route")
    assert route[2] == {
        "ingress": [
            {"hostname": HOST, "service": "http://homelab-ntfy:80"},
            {"service": "http_status:404"},
        ]
    }
    (dns,) = fake.named("dns.create")
    assert dns[1]["content"] == f"{NEW_ID}.cfargotunnel.com"
    assert (
        dns[1]["type"] == "CNAME"
        and dns[1]["proxied"] is True
        and dns[1]["name"] == HOST
    )
    (rules,) = fake.named("rules")
    assert rules[1] == "http_request_cache_settings"
    (ours,) = rules[2]
    assert ours["expression"] == f'(http.host eq "{HOST}")'
    assert ours["action"] == "set_cache_settings" and ours["action_parameters"] == {
        "cache": False
    }
    assert token.read_text() == "connector-token"
    assert stat.S_IMODE(token.stat().st_mode) == 0o600


def test_an_old_tunnels_record_is_replaced_and_other_cache_rules_are_kept(tmp_path):
    other_rule = {
        "id": "r1",
        "expression": "true",
        "action": "set_cache_settings",
        "action_parameters": {"cache": True},
    }
    fake = Fake(
        records=[
            {
                "id": "old",
                "name": HOST,
                "type": "CNAME",
                "content": "old-id.cfargotunnel.com",
            }
        ],
        rules=[other_rule],
    )
    run(fake, tmp_path)
    assert fake.named("dns.delete") == [("dns.delete", "old")]
    (rules,) = fake.named("rules")
    assert rules[2][0] == other_rule and len(rules[2]) == 2


def test_a_second_run_reuses_everything(tmp_path):
    ours = {
        "id": "x",
        "ref": ec.CACHE_RULE_REF,
        "expression": f'(http.host eq "{HOST}")',
        "action": "set_cache_settings",
        "action_parameters": {"cache": False},
    }
    fake = Fake(
        tunnels=[
            {
                "id": NEW_ID,
                "name": "home",
                "status": "healthy",
                "created_at": "2026-12-23",
            }
        ],
        records=[
            {
                "id": "r",
                "name": HOST,
                "type": "CNAME",
                "content": f"{NEW_ID}.cfargotunnel.com",
            }
        ],
        rules=[ours],
    )
    run(fake, tmp_path)
    assert (
        not fake.named("tunnel.create")
        and not fake.named("dns.create")
        and not fake.named("dns.delete")
    )
    assert not fake.named("rules")


def test_a_record_that_is_not_a_tunnel_is_left_alone(tmp_path):
    fake = Fake(
        records=[{"id": "a", "name": HOST, "type": "A", "content": "203.0.113.7"}]
    )
    with pytest.raises(ec.EdgeError, match="not a tunnel"):
        run(fake, tmp_path)
    assert not fake.named("dns.delete") and not fake.named("dns.create")


def test_an_old_tunnel_is_deleted_only_when_asked_and_not_running(tmp_path):
    old = {
        "id": "old-id",
        "name": "ntfy-2023",
        "status": "inactive",
        "created_at": "2023-05-01",
    }
    fake = Fake(tunnels=[old])
    run(fake, tmp_path)
    assert not fake.named("tunnel.delete")
    fake = Fake(tunnels=[old])
    run(fake, tmp_path, delete_tunnel="ntfy-2023")
    assert fake.named("tunnel.delete") == [("tunnel.delete", "old-id")]
    healthy = Fake(tunnels=[{**old, "status": "healthy"}])
    with pytest.raises(ec.EdgeError, match="healthy"):
        run(healthy, tmp_path, delete_tunnel="ntfy-2023")
    with pytest.raises(ec.EdgeError, match="refusing"):
        run(Fake(tunnels=[{**old, "name": "home"}]), tmp_path, delete_tunnel="home")


def test_dry_run_changes_nothing(tmp_path):
    fake = Fake(
        records=[
            {
                "id": "old",
                "name": HOST,
                "type": "CNAME",
                "content": "old-id.cfargotunnel.com",
            }
        ]
    )
    token = run(fake, tmp_path, dry_run=True)
    assert [c[0] for c in fake.calls] == []
    assert not token.exists()


@pytest.mark.parametrize(
    "kw,match",
    [
        ({"token_status": "disabled"}, "not active"),
        ({"zone_status": "pending"}, "pending"),
    ],
)
def test_a_bad_token_or_zone_stops_before_any_change(tmp_path, kw, match):
    fake = Fake(**kw)
    with pytest.raises(ec.EdgeError, match=match):
        run(fake, tmp_path)
    assert fake.calls == []


def test_the_api_token_comes_from_edge_env_then_the_main_env():
    assert ec.read_api_token({"CLOUDFLARED": "'abc'"}, {"CLOUDFLARED": "main"}) == "abc"
    assert ec.read_api_token({}, {"CLOUDFLARED": "main"}) == "main"
    for envs in (({}, {}), ({"CLOUDFLARED": "  "}, {})):
        with pytest.raises(ec.EdgeError, match="CLOUDFLARED"):
            ec.read_api_token(*envs)


def test_the_hostname_comes_from_ntfys_base_url():
    assert ec.hostname({"NTFY_BASE_URL": "https://ntfy.example.org"}) == HOST
    with pytest.raises(ec.EdgeError):
        ec.hostname({})
