"""hearth/build/squid.conf: the build sandbox reaches the public internet and nothing private.

The test evaluates the file the way Squid does (https://wiki.squid-cache.org/SquidFaq/SquidAcl): `http_access` lines in
order, the first whose ACLs all match decides, lines of one ACL name are OR-ed. For `dst`, Squid 6 matches when ANY address
a name resolves to is in the list (src/acl/DestinationIp.cc), so a public name that also resolves to a private address is
caught; `resolved` below stands for that DNS answer.
"""

from __future__ import annotations

import ipaddress
from pathlib import Path

import pytest

CONF = Path(__file__).resolve().parents[3] / "hearth/build/squid.conf"


def parse():
    acls: dict[str, tuple[str, list[str]]] = {}
    access: list[tuple[str, list[str]]] = []
    for line in CONF.read_text().splitlines():
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        if words[0] == "acl":
            _, name, kind, *values = words
            acls.setdefault(name, (kind, []))[1].extend(values)
        elif words[0] == "http_access":
            access.append((words[1], words[2:]))
    return acls, access


def allowed(client: str, resolved: list[str], port: int = 443, method: str = "CONNECT"):
    acls, access = parse()

    def inside(address: str, nets: list[str]) -> bool:
        ip = ipaddress.ip_address(address)
        return any(ip in ipaddress.ip_network(n) for n in nets)

    def match(name: str) -> bool:
        negate = name.startswith("!")
        name = name.lstrip("!")
        if name == "all":
            result = True
        elif name == "manager":
            result = False
        else:
            kind, values = acls[name]
            if kind == "src":
                result = inside(client, values)
            elif kind == "dst":
                result = any(inside(a, values) for a in resolved)
            elif kind == "port":
                result = str(port) in values
            elif kind == "method":
                result = method in values
            else:
                raise AssertionError(f"ACL type {kind} is not modelled")
        return result != negate

    for verdict, names in access:
        if all(match(n) for n in names):
            return verdict == "allow"
    raise AssertionError("no http_access line matched")


SANDBOX = "10.200.7.3"  # public-scan: ok (a Docker network address of the kind the sandbox has)
PUBLIC = "93.184.215.14"

PRIVATE = [
    "127.0.0.1",
    "0.0.0.0",
    "10.1.2.3",  # public-scan: ok (test address)
    "172.17.0.1",  # public-scan: ok (test address: the host seen from a bridge)
    "192.168.1.1",  # public-scan: ok (test address)
    "100.100.100.200",
    "169.254.169.254",
    "224.0.0.251",
    "255.255.255.255",
    "::1",
    "fe80::1",
    "fd00::1",
    "64:ff9b::a00:1",
    "2002:c0a8:101::1",
]


@pytest.mark.parametrize("address", PRIVATE)
def test_private_and_special_addresses_are_refused(address):
    assert allowed(SANDBOX, [address]) is False
    assert allowed(SANDBOX, [address], port=80, method="GET") is False


def test_public_addresses_are_allowed_on_web_ports():
    assert allowed(SANDBOX, [PUBLIC]) is True
    assert allowed(SANDBOX, [PUBLIC], port=80, method="GET") is True
    assert allowed(SANDBOX, ["2606:4700:4700::1111"]) is True


def test_a_public_name_that_also_resolves_to_a_private_address_is_refused():
    lan = PRIVATE[4]
    assert allowed(SANDBOX, [PUBLIC, lan]) is False
    assert allowed(SANDBOX, [lan, PUBLIC]) is False


@pytest.mark.parametrize(
    ("port", "method"), [(22, "CONNECT"), (80, "CONNECT"), (8013, "GET")]
)
def test_other_ports_and_tunnels_are_refused(port, method):
    assert allowed(SANDBOX, [PUBLIC], port=port, method=method) is False


def test_clients_from_public_addresses_are_refused():
    assert allowed(PUBLIC, [PUBLIC]) is False


def test_ipv4_mapped_range_is_not_blocked():
    """Squid holds every IPv4 address as ::ffff:a.b.c.d, so that range in a dst ACL would refuse all of IPv4."""
    acls, _ = parse()
    for kind, values in acls.values():
        if kind == "dst":
            assert "::ffff:0:0/96" not in values


def test_nothing_is_cached_or_logged_to_disk():
    text = CONF.read_text()
    assert "cache deny all" in text
    assert "pid_filename none" in text
    assert "cache_dir" not in text
    assert "access_log stdio:/dev/stdout" in text
