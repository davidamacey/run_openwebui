#!/usr/bin/env python3
"""Set up the Cloudflare side of hearth-edge with one API token (docs/REMOTE_ACCESS.md, "Cloudflare by API").

    .venv/bin/python scripts/edge_cloudflare.py [--dry-run] [--delete-tunnel <old name>]

What it does, each step skipped when already done:
1. checks the token (CLOUDFLARED in edge/.env or .env) and finds the zone of the domain in edge/.env's NTFY_BASE_URL;
2. lists the account's tunnels and removes an old DNS record for ntfy.<domain> that points at another tunnel;
3. creates the remotely managed tunnel `home` and saves its connector token to edge/tunnel_token (mode 600);
4. sends the tunnel one route, ntfy.<domain> -> http://homelab-ntfy:80, and a catch-all 404;
5. creates the proxied CNAME ntfy.<domain> -> <tunnel id>.cfargotunnel.com;
6. adds a cache rule that bypasses the cache for ntfy.<domain>, keeping the zone's other cache rules.

Uses Cloudflare's official SDK (cloudflare 5.11.0): zero_trust.tunnels.cloudflared, dns.records, rulesets.phases.
Bot Fight Mode has no API on the free plan; turn it off in the dashboard. Nothing secret is printed.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import cloudflare
from cloudflare import Cloudflare

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edge import ENV_FILE, EdgeError, read_env, write_private

log = logging.getLogger("edge-cloudflare")

ROOT = Path(__file__).resolve().parent.parent
TUNNEL_TOKEN_FILE = ROOT / "edge/tunnel_token"
TUNNEL_NAME = "home"
TOKEN_VAR = "CLOUDFLARED"
MAIN_ENV_FILE = ROOT / ".env"
SERVICE = "http://homelab-ntfy:80"
CACHE_PHASE = "http_request_cache_settings"
CACHE_RULE_REF = "hearth_edge_ntfy_no_cache"
TUNNEL_SUFFIX = ".cfargotunnel.com"


def hostname(env: dict[str, str]) -> str:
    host = urlsplit(env.get("NTFY_BASE_URL", "")).hostname or ""
    if not host.startswith("ntfy."):
        raise EdgeError(
            "edge/.env has no NTFY_BASE_URL=https://ntfy.<domain>; run scripts/edge.sh init first"
        )
    return host


def read_api_token(*envs: dict[str, str]) -> str:
    """The API token from edge/.env, then the main .env (both mode 600 and git-ignored), as CLOUDFLARED."""
    for env in envs:
        token = env.get(TOKEN_VAR, "").strip().strip("'\"")
        if token:
            return token
    raise EdgeError(
        f"no {TOKEN_VAR}= line in edge/.env or .env (docs/REMOTE_ACCESS.md)"
    )


class Setup:
    """The six steps; `client` is a Cloudflare SDK client (a fake in tests)."""

    def __init__(
        self,
        client: Any,
        host: str,
        dry_run: bool = False,
        token_file: Path = TUNNEL_TOKEN_FILE,
    ):
        self.cf = client
        self.host = host
        self.domain = host.removeprefix("ntfy.")
        self.dry_run = dry_run
        self.token_file = token_file

    def run(self, delete_tunnel: str | None = None) -> None:
        status = self.cf.user.tokens.verify()
        if getattr(status, "status", None) != "active":
            raise EdgeError("Cloudflare says the API token is not active")
        zone_id, account_id = self.zone()
        tunnel_id = self.tunnel(account_id, delete_tunnel)
        self.route(account_id, tunnel_id)
        self.dns(zone_id, tunnel_id)
        self.cache_rule(zone_id)
        log.info("done: https://%s -> tunnel %s -> %s", self.host, TUNNEL_NAME, SERVICE)

    def zone(self) -> tuple[str, str]:
        zones = list(self.cf.zones.list(name=self.domain))
        if not zones:
            raise EdgeError(
                f"no zone {self.domain} visible to this token (Zone > Zone > Read, that zone)"
            )
        zone = zones[0]
        if zone.status != "active":
            raise EdgeError(f"zone {self.domain} is {zone.status}, not active")
        log.info("zone %s is active", self.domain)
        return zone.id, zone.account.id

    def tunnel(self, account_id: str, delete_tunnel: str | None) -> str:
        tunnels = list(
            self.cf.zero_trust.tunnels.cloudflared.list(
                account_id=account_id, is_deleted=False
            )
        )
        for each in tunnels:
            log.info(
                "tunnel %r: %s, created %s",
                each.name,
                each.status,
                str(each.created_at)[:10],
            )
        if delete_tunnel:
            self._delete_tunnel(
                account_id,
                [t for t in tunnels if t.name == delete_tunnel],
                delete_tunnel,
            )
        mine = [t for t in tunnels if t.name == TUNNEL_NAME]
        if mine:
            tunnel_id = mine[0].id
            log.info("tunnel %s exists", TUNNEL_NAME)
        elif self.dry_run:
            log.info("would create tunnel %s", TUNNEL_NAME)
            return "<new tunnel>"
        else:
            tunnel_id = self.cf.zero_trust.tunnels.cloudflared.create(
                account_id=account_id, name=TUNNEL_NAME, config_src="cloudflare"
            ).id
            log.info("created tunnel %s", TUNNEL_NAME)
        if not self.dry_run:
            token = self.cf.zero_trust.tunnels.cloudflared.token.get(
                tunnel_id, account_id=account_id
            )
            write_private(self.token_file, token)
            log.info("saved the connector token to %s", self.token_file.name)
        return tunnel_id

    def _delete_tunnel(self, account_id: str, found: list[Any], name: str) -> None:
        if not found:
            log.info("no tunnel named %r to delete", name)
            return
        if name == TUNNEL_NAME:
            raise EdgeError(
                f"refusing to delete {TUNNEL_NAME}, the tunnel this script manages"
            )
        old = found[0]
        if old.status == "healthy":
            raise EdgeError(
                f"tunnel {name!r} is healthy: a connector still runs somewhere; stop it first"
            )
        if self.dry_run:
            log.info("would delete tunnel %r", name)
            return
        self.cf.zero_trust.tunnels.cloudflared.connections.delete(
            old.id, account_id=account_id
        )
        self.cf.zero_trust.tunnels.cloudflared.delete(old.id, account_id=account_id)
        log.info("deleted tunnel %r", name)

    def route(self, account_id: str, tunnel_id: str) -> None:
        ingress = [
            {"hostname": self.host, "service": SERVICE},
            {"service": "http_status:404"},
        ]
        if self.dry_run:
            log.info("would route %s -> %s", self.host, SERVICE)
            return
        self.cf.zero_trust.tunnels.cloudflared.configurations.update(
            tunnel_id, account_id=account_id, config={"ingress": ingress}
        )
        log.info("route %s -> %s", self.host, SERVICE)

    def dns(self, zone_id: str, tunnel_id: str) -> None:
        target = f"{tunnel_id}{TUNNEL_SUFFIX}"
        records = list(
            self.cf.dns.records.list(zone_id=zone_id, name={"exact": self.host})
        )
        for record in records:
            if record.type == "CNAME" and record.content == target:
                log.info(
                    "DNS record %s already points at tunnel %s", self.host, TUNNEL_NAME
                )
                return
            if record.type != "CNAME" or not str(record.content).endswith(
                TUNNEL_SUFFIX
            ):
                raise EdgeError(
                    f"{self.host} has a {record.type} record that is not a tunnel; remove it by hand"
                )
            if self.dry_run:
                log.info("would delete the old record %s (another tunnel)", self.host)
            else:
                self.cf.dns.records.delete(record.id, zone_id=zone_id)
                log.info(
                    "deleted the old record %s (it pointed at another tunnel)",
                    self.host,
                )
        if self.dry_run:
            log.info("would create CNAME %s -> the tunnel", self.host)
            return
        self.cf.dns.records.create(
            zone_id=zone_id,
            name=self.host,
            type="CNAME",
            content=target,
            proxied=True,
            ttl=1,
            comment="hearth-edge ntfy (run_openwebui scripts/edge_cloudflare.py)",
        )
        log.info("created CNAME %s -> tunnel %s", self.host, TUNNEL_NAME)

    def cache_rule(self, zone_id: str) -> None:
        try:
            current = self.cf.rulesets.phases.get(CACHE_PHASE, zone_id=zone_id)
            rules = [_keep(rule) for rule in (current.rules or [])]
        except cloudflare.NotFoundError:
            rules = []
        ours = {
            "ref": CACHE_RULE_REF,
            "description": "ntfy no cache (hearth-edge): alert pictures stay off Cloudflare's cache",
            "expression": f'(http.host eq "{self.host}")',
            "action": "set_cache_settings",
            "action_parameters": {"cache": False},
            "enabled": True,
        }
        others = [rule for rule in rules if rule.get("ref") != CACHE_RULE_REF]
        if len(others) != len(rules) and any(_same(rule, ours) for rule in rules):
            log.info("cache rule for %s exists", self.host)
            return
        if self.dry_run:
            log.info(
                "would add the cache rule for %s (keeping %d other rules)",
                self.host,
                len(others),
            )
            return
        self.cf.rulesets.phases.update(
            CACHE_PHASE, zone_id=zone_id, rules=[*others, ours]
        )
        log.info(
            "cache rule: bypass cache for %s (kept %d other rules)",
            self.host,
            len(others),
        )


_RULE_FIELDS = (
    "id",
    "ref",
    "description",
    "expression",
    "action",
    "action_parameters",
    "enabled",
)


def _keep(rule: Any) -> dict[str, Any]:
    data = (
        rule.model_dump(exclude_none=True)
        if hasattr(rule, "model_dump")
        else dict(rule)
    )
    return {key: data[key] for key in _RULE_FIELDS if key in data}


def _same(rule: dict[str, Any], ours: dict[str, Any]) -> bool:
    return rule.get("ref") == ours["ref"] and all(
        rule.get(k) == ours[k] for k in ("expression", "action_parameters")
    )


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="edge-cloudflare: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show what would change, change nothing"
    )
    parser.add_argument(
        "--delete-tunnel",
        metavar="NAME",
        help="delete an old tunnel that is not healthy",
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        env = read_env(ENV_FILE)
        main = read_env(MAIN_ENV_FILE) if MAIN_ENV_FILE.exists() else {}
        client = Cloudflare(
            api_token=read_api_token(env, main), max_retries=2, timeout=30.0
        )
        Setup(client, hostname(env), args.dry_run).run(args.delete_tunnel)
    except (EdgeError, cloudflare.APIError, OSError) as err:
        # APIError text holds Cloudflare's message and code, never the token.
        log.error("%s", err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
