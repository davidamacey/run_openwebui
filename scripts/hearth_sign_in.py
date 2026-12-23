"""Hearth behind the home sign-in gate: the database settings, the gate's headers and the reports.

Used by scripts/hearth_configure.py. Standard library only, like that script.
"""

from __future__ import annotations

import re
from pathlib import Path

# Hearth's gate secret (compose/hearth-sso.yaml mounts the same file) and the gate's list of people, both made by the
# gate's setup and never committed.
SECRET_FILE = "gate/secrets/gate_secret/hearth"
USERS_FILE = "gate/data/authelia/users_database.yml"
# The groups a person can have at the gate. Hearth keeps a person only in groups with these names.
GATE_GROUPS = ("Family", "Kids", "Admins")
BYPASS = "MFA_ALLOW_TRUSTED_HEADER_BYPASS"
# The users file is YAML (JSON reads the same way here); only the e-mail values are taken from it.
EMAIL = re.compile(
    r"""["']?\bemail["']?[ \t]*:[ \t]*["']?([^\s"',\[\]{}#]+@[^\s"',\[\]{}#]+)"""
)


def enabled(env: dict[str, str]) -> bool:
    return env.get("HEARTH_SSO") == "1"


def direct_url(env: dict[str, str]) -> str:
    """Hearth's loopback port: the public address belongs to the gate, which would ask this script to sign in."""
    return f"http://127.0.0.1:{env.get('HEARTH_PORT') or '8010'}"


def read_secret(root: Path) -> str:
    """The gate secret, or an empty string when the file is missing."""
    path = root / SECRET_FILE
    return path.read_text().strip() if path.is_file() else ""


def gate_headers(email: str, secret: str) -> dict[str, str]:
    """What the gate's proxy adds to a signed-in request. Open WebUI takes the password sign-in from it alone."""
    return {"Remote-Email": email, "X-Gate-Secret": secret}


def settings(current: dict, public_url: str | None) -> dict:
    """The admin settings to change, from the current ones; empty when all are already set.

    Gate people get a working account at once and nobody can sign up with a password. `public_url` is the address
    to save as Hearth's own, which Open WebUI reads from the environment on the first boot only.
    """
    wanted = {"ENABLE_SIGNUP": False, "DEFAULT_USER_ROLE": "user", BYPASS: True}
    if public_url:
        wanted["WEBUI_URL"] = public_url
    return {key: value for key, value in wanted.items() if current.get(key) != value}


def gate_emails(path: Path) -> set[str] | None:
    """The e-mail addresses of the gate's users, lower case; None when there is no users file."""
    if not path.is_file():
        return None
    return {match.lower() for match in EMAIL.findall(path.read_text())}


def unmatched(users: list[dict], emails: set[str]) -> list[dict]:
    """Accounts in use whose e-mail no gate user has: the gate would give their owner a new, empty account."""
    return [
        user
        for user in users
        if not user.get("archived_at")
        and str(user.get("email", "")).lower() not in emails
    ]


def emptied_groups(groups: list[dict]) -> list[str]:
    """Names of the Hearth groups no gate group matches: each sign-in takes the person out of them."""
    return sorted(
        str(g.get("name")) for g in groups if g.get("name") not in GATE_GROUPS
    )
