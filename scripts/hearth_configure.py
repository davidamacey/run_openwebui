#!/usr/bin/env python3
"""Apply the Hearth settings that Open WebUI keeps in its database, through its admin API.

Image and video connections, speech (read aloud), the Claude connection, the family and kids groups, default
permissions, workspace tools (with their valves), model presets and the Hearth Build machine
have no env form in Open WebUI v0.14.3 (or are read on the first boot only), so this script signs in as the admin and sets them. It is idempotent: run it
again after any change. Standard library only, so it runs with
``python3 -I scripts/hearth_configure.py`` anywhere.

Who may use what (see docs/HEARTH.md, "Accounts for your family"): models and tools are granted
to groups, never to everyone. A preset's access_grants name the group ("Family", "Kids"); the
script turns the name into the group's id. New accounts are put in Kids by default.

Input files (a missing one is reported and skipped):
  hearth/generated/webui-connections.json   {"images": <ImagesConfig>, "videos": <VideosConfig>,
                                             "speech": {"url", "key", "model", "voice"}}
  hearth/webui/tools/<id>.py                a tool; <id>.valves.json holds its valves
  hearth/webui/models/<id>.json             a model preset (the ModelForm body)

Environment: HEARTH_PUBLIC_URL, WEBUI_ADMIN_EMAIL, WEBUI_ADMIN_PASSWORD, HEARTH_API_KEY,
ANTHROPIC_API_KEY for the Claude connection the presets use, and HEARTH_BUILD_KEY for the build machine
(without either key that step is skipped).
Secrets are never printed; --dry-run shows them as ***.

The sign-in step (scripts/hearth_sign_in.py) runs with HEARTH_SSO=1, or when named with --only sign-in. With HEARTH_SSO=1
this script reaches Hearth on 127.0.0.1:HEARTH_PORT and signs in the way the gate's proxy does, with the admin e-mail and
the gate secret, because Open WebUI then takes no password sign-in.

Endpoints (Open WebUI v0.14.3, backend/open_webui/routers): auths.py /signin, /add,
/admin/config, images.py /config and /config/update, videos.py /config and /config/update,
audio/__init__.py /config and /config/update, openai.py (prefix /openai) /config and
/config/update, groups.py /, /create, /id/{id}/update,
/id/{id}/users/add and /remove, users.py /all and /default/permissions, tools.py /create,
/id/{id}, /id/{id}/update, /id/{id}/access/update, /id/{id}/valves/update, models.py /create,
/model, /model/update, /model/access/update, configs.py /machines and /machines/verify, chats.py
/config. The model and tool update routes ignore
access_grants, so the access/update routes are what narrow an existing row.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hearth_sign_in

log = logging.getLogger("hearth_configure")

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_S = 30
OWN_PREFIX = "hearth-"
STEPS = (
    "images",
    "videos",
    "speech",
    "claude",
    "search",
    "groups",
    "permissions",
    "tools",
    "models",
    "machine",
    # Last: changing the second-step bypass signs every session out.
    "sign-in",
)
# Open WebUI recognises this address as Anthropic's (utils/anthropic.py is_anthropic_url). Chats go to its
# OpenAI-compatible /chat/completions. Only the model the presets use is listed, so no dearer one is offered.
CLAUDE_URL = "https://api.anthropic.com/v1"
CLAUDE_MODEL = "claude-haiku-5-5"
# compose/hearth-build.yaml: the sandbox's name on the network Open WebUI shares with it
MACHINE_URL = "http://hearth-build:8000"
FAMILY = "Family"
KIDS = "Kids"
GROUPS = {
    FAMILY: "Adults: every Hearth model and tool.",
    KIDS: "Children: the Hearth Kids assistant only, no tools.",
}
# Open WebUI gives every account these by default, and each is a way round the child rules.
# Group permissions only ever add rights (utils/access_control combine_permissions), so they
# are off in the default permissions and granted to Family.
ADULT_PERMISSIONS = {
    "chat": ("controls", "system_prompt", "params"),
    "features": ("web_search", "code_interpreter", "tether", "memories"),
}
# Web search through the SearXNG service in compose/hearth.yaml (WebConfig in routers/retrieval.py; the update
# route writes only the fields sent). Who may search is the web_search right above: Family only.
SEARCH_SETTINGS = {
    "ENABLE_WEB_SEARCH": True,
    "WEB_SEARCH_ENGINE": "searxng",
    "SEARXNG_QUERY_URL": "http://searxng:8080/search",
    "WEB_SEARCH_RESULT_COUNT": 5,
    "WEB_SEARCH_CONCURRENT_REQUESTS": 2,
}
# Fields of the admin config that are only written when sent (auths.py update_admin_config).
# Changing them needs a fresh human sign-in, and this script has no business with them.
SIGN_IN_POLICY_FIELDS = (
    "ENABLE_MFA",
    "MFA_ALLOW_OAUTH_BYPASS",
    "MFA_ALLOW_TRUSTED_HEADER_BYPASS",
    "ENABLE_REAUTHENTICATION",
    "REAUTHENTICATION_MAX_AGE",
)
# Made-up addresses; .invalid never resolves.
FAMILY_TEST_EMAIL = "family-test@hearth.invalid"  # public-scan: ok
KID_TEST_EMAIL = "kid-test@hearth.invalid"  # public-scan: ok
TEST_ACCOUNTS = {
    FAMILY: ("Family test", FAMILY_TEST_EMAIL),
    KIDS: ("Kid test", KID_TEST_EMAIL),
}
PLACEHOLDER = re.compile(r"\$\{([A-Z0-9_]+)\}")
SECRET_ENV = (
    "HEARTH_API_KEY",
    "WEBUI_ADMIN_PASSWORD",
    "HEARTH_BUILD_KEY",
    "RING_DETECTOR_READ_TOKEN",
    "OPENSUITE_TOOL_TOKEN",
    "OPENPAPERS_HEARTH_TOKEN",
    "OP_HEARTH_KEY",
    "OT_HEARTH_PASSWORD",
    "ANTHROPIC_API_KEY",
    "HEARTH_ENGINE_KEY",
)
# OpenSpeakers needs no token on the Hearth network; the ring detector, OpenSuite, OpenPapers and Claude may not be set up;
# without HEARTH_PUBLIC_URL the OpenSuite tool's host is empty and it leaves links out.
OPTIONAL_ENV = (
    "OPENSPEAKERS_API_TOKEN",
    "RING_DETECTOR_READ_TOKEN",
    "OPENSUITE_TOOL_TOKEN",
    "HEARTH_PUBLIC_HOST",
    "ANTHROPIC_API_KEY",
    "OPENPAPERS_HEARTH_TOKEN",
    "OPENPAPERS_PUBLIC_HOST",
    "OPENPAPERS_HEARTH_PEOPLE",
    "OPENPAPERS_DEFAULT_PERSON",
    "OP_HEARTH_KEY",
    "OP_HEARTH_LIBRARY",
    "OT_HEARTH_USERNAME",
    "OT_HEARTH_PASSWORD",
    "HEARTH_SOUND_WEB_URL",
)
# Web pages the chat tools link to: by default each app's published port on Hearth's own host, so a link opened on a
# phone reaches the app. Set the variable in .env to override one (for example once a gateway serves the apps).
# A scheme of None follows HEARTH_PUBLIC_URL; Cropwright serves only HTTPS.
APP_LINK_PORTS: dict[str, tuple[str | None, int]] = {
    "HEARTH_TRANSCRIPTS_WEB_URL": (None, 5173),  # OpenTranscribe frontend
    "HEARTH_PHOTOS_WEB_URL": (
        "https",
        5184,
    ),  # OpenProcessor's Cropwright (OP_CROPWRIGHT_PORT)
    "HEARTH_SOUND_WEB_URL": (None, 5773),  # OpenSoundRoom's page (job links)
}


# An unset secret may come from a file named in NAME_FILE (the Docker `_FILE` convention), else from a
# default file in a sibling OpenSuite checkout, so neither needs a copy in .env: the chat tool's token
# (written by OpenSuite's make_secrets.sh) and the household's one Anthropic key, and OpenTranscribe's engine secret. OpenPapers writes its token for
# Hearth into our git-ignored secrets/ folder, OpenProcessor its read-only library key, and OpenTranscribe the password of Hearth's account.
SECRET_FILE_DEFAULTS = {
    "OPENSUITE_TOOL_TOKEN": "../OpenSuite/secrets-hearth/tool_token",
    "ANTHROPIC_API_KEY": "../OpenSuite/secrets/llm_api_key",
    "OPENPAPERS_HEARTH_TOKEN": "secrets/openpapers_hearth_token",
    "OP_HEARTH_KEY": "secrets/op_key_core",
    "OT_HEARTH_PASSWORD": "secrets/ot_hearth_password",
    # Hearth's client secret, made by OpenTranscribe's `--with-engine-share hearth` (docs/HEARTH.md).
    "HEARTH_ENGINE_KEY": "../OpenTranscribe/secrets/ot_engine_client_hearth",
}


def with_secret_files(env: dict[str, str]) -> dict[str, str]:
    """Return env with each unset secret read from NAME_FILE, or from its default file when present."""
    env = dict(env)
    for name in SECRET_ENV:
        if env.get(name):
            continue
        given = env.get(f"{name}_FILE")
        default = SECRET_FILE_DEFAULTS.get(name)
        path = Path(given) if given else (ROOT / default).resolve() if default else None
        if path is not None and path.is_file():
            env[name] = path.read_text().strip()
    return env


def with_app_links(env: dict[str, str]) -> dict[str, str]:
    """Return env with a link address for every app in APP_LINK_PORTS that env does not set already."""
    public = urllib.parse.urlsplit(env.get("HEARTH_PUBLIC_URL", ""))
    if not public.scheme or not public.hostname:
        return dict(env)
    for name in (*APP_LINK_PORTS, "HEARTH_PUBLIC_HOST"):
        if hearth_sign_in.enabled(env) and not env.get(name):
            log.warning(
                "set %s: the default, made from Hearth's name on the gate, does not open the app",
                name,
            )
    host = f"[{public.hostname}]" if ":" in public.hostname else public.hostname
    defaults = {
        name: f"{scheme or public.scheme}://{host}:{port}"
        for name, (scheme, port) in APP_LINK_PORTS.items()
    }
    # The OpenSuite tool builds its links from a host name, not an address.
    defaults["HEARTH_PUBLIC_HOST"] = public.hostname
    return {**defaults, **{key: value for key, value in env.items() if value}}


class ConfigureError(RuntimeError):
    """A step failed; the message carries the server's detail."""


def substitute(value: Any, env: dict[str, str]) -> Any:
    """Replace ${NAME} in every string of a JSON value; an unset name is an error."""
    if isinstance(value, str):

        def fill(match: re.Match[str]) -> str:
            name = match.group(1)
            if not env.get(name) and name not in OPTIONAL_ENV:
                raise ConfigureError(
                    f"placeholder ${{{name}}} has no value in the environment"
                )
            return env.get(name, "")

        return PLACEHOLDER.sub(fill, value)
    if isinstance(value, list):
        return [substitute(item, env) for item in value]
    if isinstance(value, dict):
        return {key: substitute(item, env) for key, item in value.items()}
    return value


def merge_connections(existing: list[dict], ours: list[dict]) -> list[dict]:
    """Keep connections not named hearth-*; replace or add ours."""
    foreign = [c for c in existing if not str(c.get("id", "")).startswith(OWN_PREFIX)]
    return foreign + list(ours)


def _mask_field(name: str, value: Any, secrets: list[str]) -> Any:
    if (name == "key" or name.endswith("API_KEY")) and isinstance(value, str) and value:
        return "***"
    if name.endswith("API_KEYS") and isinstance(value, list):
        return ["***" if item else item for item in value]
    return mask(value, secrets)


def mask(value: Any, secrets: list[str]) -> Any:
    """Copy of a JSON value with secret values and every non-empty 'key', '..._API_KEY' or '..._API_KEYS' field
    shown as ***."""
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "***")
        return value
    if isinstance(value, list):
        return [mask(item, secrets) for item in value]
    if isinstance(value, dict):
        return {k: _mask_field(k, v, secrets) for k, v in value.items()}
    return value


def connections_payload(kind: str, current: dict, generated: dict) -> dict:
    """ImagesConfig or VideosConfig body: generated values over current ones, connections merged."""
    field = "IMAGE_CONNECTIONS" if kind == "images" else "VIDEO_CONNECTIONS"
    body = {**current, **{k: v for k, v in generated.items() if k != field}}
    body[field] = merge_connections(
        current.get(field) or [], generated.get(field) or []
    )
    return body


def claude_payload(current: dict, key: str) -> dict:
    """OpenAIConfigForm body with the Anthropic connection added, or updated in place; other connections kept."""
    urls = list(current.get("OPENAI_API_BASE_URLS") or [])
    keys = list(current.get("OPENAI_API_KEYS") or [])
    keys += [""] * (len(urls) - len(keys))
    configs = dict(current.get("OPENAI_API_CONFIGS") or {})
    index = next(
        (i for i, url in enumerate(urls) if url.rstrip("/") == CLAUDE_URL), len(urls)
    )
    if index == len(urls):
        urls.append(CLAUDE_URL)
        keys.append(key)
    keys[index] = key
    configs[str(index)] = {
        **configs.get(str(index), {}),
        "enable": True,
        "model_ids": [CLAUDE_MODEL],
    }
    return {
        "ENABLE_OPENAI_API": True,
        "OPENAI_API_BASE_URLS": urls,
        "OPENAI_API_KEYS": keys,
        "OPENAI_API_CONFIGS": configs,
    }


def machine_connection(key: str) -> dict:
    """The build sandbox as an Open WebUI machine: no access grants (admins only) and no tunnel back into Open WebUI,
    so the agent gets none of the chat's tools, connectors or files (MachineConnection, routers/configs.py)."""
    return {
        "id": "hearth-build",
        "name": "Hearth Build",
        "url": MACHINE_URL,
        "path": "/openapi.json",
        "key": key,
        "auth_type": "bearer",
        "enabled": True,
        "server_type": "terminal",
        "config": {"access_grants": [], "open_webui_access": False},
    }


def with_adult_permissions(current: dict, allowed: bool) -> dict:
    """Permissions with every ADULT_PERMISSIONS entry set to `allowed`, the rest kept."""
    body = json.loads(json.dumps(current))
    for section, names in ADULT_PERMISSIONS.items():
        body.setdefault(section, {}).update(dict.fromkeys(names, allowed))
    return body


def permissions_payload(current: dict) -> dict:
    """The default permissions: image and video generation on, the adult rights off."""
    body = with_adult_permissions(current, False)
    features = body["features"]
    features["image_generation"] = True
    features["video_generation"] = True
    return body


def read_grant(group: str) -> dict:
    return {"principal_type": "group", "principal_id": group, "permission": "read"}


def speech_payload(
    current: dict, speech: dict | None, transcription: dict | None
) -> dict:
    """Audio config body (TTSConfigForm, STTConfigForm): read aloud and the microphone through the entries' OpenAI APIs."""
    body = json.loads(json.dumps(current))
    for side, wanted in (("tts", speech), ("stt", transcription)):
        settings = body.setdefault(side, {})
        if wanted is None:
            continue
        settings.update(
            {
                "ENGINE": "openai",
                "OPENAI_API_BASE_URL": wanted["url"].rstrip("/"),
                "OPENAI_API_KEY": wanted.get("key", ""),
                "MODEL": wanted["default_model"],
            }
        )
    return body


def _frontmatter(source: str, key: str) -> str | None:
    match = re.search(rf"^{key}:\s*(.+)$", source, flags=re.MULTILINE)
    return match.group(1).strip() if match else None


def tool_form(tool_id: str, source: str, family_id: str) -> dict:
    """ToolForm body (models/tools.py). Only Family may use a tool."""
    return {
        "id": tool_id,
        "name": _frontmatter(source, "title") or tool_id,
        "content": source,
        "meta": {"description": _frontmatter(source, "description") or ""},
        "access_grants": [read_grant(family_id)],
    }


def model_form(body: dict, group_ids: dict[str, str]) -> dict:
    """ModelForm body (models/models.py) with group names in the grants turned into ids.

    A preset without access_grants is readable by Family only.
    """
    form = dict(body)
    grants = form.get("access_grants")
    if grants is None:
        grants = [read_grant(FAMILY)]
    resolved = []
    for grant in grants:
        if grant.get("principal_type") == "group":
            name = grant["principal_id"]
            if name not in group_ids:
                raise ConfigureError(f"model {form.get('id')}: unknown group {name}")
            grant = {**grant, "principal_id": group_ids[name]}
        resolved.append(grant)
    form["access_grants"] = resolved
    return form


def _detail(error: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(error.read())
        return str(payload.get("detail", payload))
    except (ValueError, AttributeError):
        return str(error.reason or "")


class Client:
    """Minimal JSON client for the Open WebUI API (urllib, bearer token, 30 s timeout)."""

    def __init__(self, base_url: str, opener: Callable[..., Any] | None = None) -> None:
        self.base = base_url.rstrip("/")
        self.token = ""
        self.sign_in_headers: dict[str, str] = {}
        self._open = opener or urllib.request.urlopen

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        allow_404: bool = False,
        headers: dict[str, str] | None = None,
    ) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with self._open(request, timeout=TIMEOUT_S) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            if allow_404 and error.code == 404:
                return None
            raise ConfigureError(
                f"{method} {path}: {error.code} {_detail(error)}"
            ) from error
        except urllib.error.URLError as error:
            raise ConfigureError(f"{method} {path}: {error.reason}") from error
        return json.loads(raw) if raw else None

    def sign_in(self, email: str, password: str) -> None:
        self.token = ""
        result = self.call(
            "POST",
            "/api/v1/auths/signin",
            {"email": email, "password": password},
            headers=self.sign_in_headers,
        )
        token = (result or {}).get("token")
        if not token:
            raise ConfigureError(
                "sign-in returned no token (is this an admin account?)"
            )
        self.token = token


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        log.warning("skipped, not found: %s", path)
        return None
    return json.loads(path.read_text())


class Applier:
    """Runs the steps; in dry-run mode it only reads and reports."""

    def __init__(
        self, client: Client, root: Path, env: dict[str, str], dry_run: bool
    ) -> None:
        self.client = client
        self.root = root
        self.env = env
        self.dry_run = dry_run
        self.secrets = [env.get(name, "") for name in SECRET_ENV] + [client.token]
        self._group_ids: dict[str, str] | None = None

    def _write(self, label: str, path: str, body: Any) -> Any:
        """POST the body and return the answer; None in a dry run."""
        if self.dry_run:
            shown = json.dumps(mask(body, self.secrets), indent=2, sort_keys=True)
            log.info("would POST %s (%s)\n%s", path, label, shown)
            return None
        log.info("%s: POST %s", label, path)
        return self.client.call("POST", path, body)

    def _generated(self, section: str) -> dict | None:
        generated = load_json(self.root / "hearth/generated/webui-connections.json")
        if generated is None or section not in generated:
            log.warning("no '%s' section in webui-connections.json, skipped", section)
            return None
        return substitute(generated[section], self.env)

    def connections(self, kind: str) -> None:
        wanted = self._generated(kind)
        if wanted is None:
            return
        current = self.client.call("GET", f"/api/v1/{kind}/config") or {}
        self._write(
            f"{kind} connections",
            f"/api/v1/{kind}/config/update",
            connections_payload(kind, current, wanted),
        )

    def speech(self) -> None:
        speech = self._generated("speech")
        transcription = self._generated("transcription")
        if speech is None and transcription is None:
            return
        current = self.client.call("GET", "/api/v1/audio/config") or {}
        self._write(
            "speech",
            "/api/v1/audio/config/update",
            speech_payload(current, speech, transcription),
        )

    def claude(self) -> None:
        key = self.env.get("ANTHROPIC_API_KEY")
        if not key:
            log.warning(
                "Claude connection skipped: ANTHROPIC_API_KEY is not set, so the Hearth assistants (%s) "
                "have no model",
                CLAUDE_MODEL,
            )
            return
        current = self.client.call("GET", "/openai/config") or {}
        self._write(
            "Claude connection",
            "/openai/config/update",
            claude_payload(current, key),
        )

    def search(self) -> None:
        self._write(
            "web search", "/api/v1/retrieval/config/update", {"web": SEARCH_SETTINGS}
        )

    def group_ids(self) -> dict[str, str]:
        """Name to id of the Family and Kids groups, creating or correcting them on first use."""
        if self._group_ids is None:
            existing = self.client.call("GET", "/api/v1/groups/") or []
            self._group_ids = {name: self._group(name, existing) for name in GROUPS}
        return self._group_ids

    def _group(self, name: str, existing: list[dict]) -> str:
        found = next((g for g in existing if g.get("name") == name), None)
        current = (found or {}).get("permissions") or {}
        permissions = with_adult_permissions(current, name == FAMILY)
        form = {
            "name": name,
            "description": (found or {}).get("description") or GROUPS[name],
            "permissions": permissions,
        }
        if found is None:
            created = self._write(f"group {name}", "/api/v1/groups/create", form)
            return created["id"] if created else f"<id of {name}>"
        if current != permissions:
            route = f"/api/v1/groups/id/{found['id']}/update"
            self._write(f"group {name}", route, form)
        return found["id"]

    def groups(self) -> None:
        """Create the groups and put every new account in Kids until an admin moves it."""
        kids = self.group_ids()[KIDS]
        current = self.client.call("GET", "/api/v1/auths/admin/config") or {}
        if current.get("DEFAULT_GROUP_ID") == kids:
            return
        body = {k: v for k, v in current.items() if k not in SIGN_IN_POLICY_FIELDS}
        body["DEFAULT_GROUP_ID"] = kids
        self._write(f"default group {KIDS}", "/api/v1/auths/admin/config", body)

    def report_ungrouped(self) -> None:
        """Name the non-admin accounts in neither group; their membership is not changed."""
        ours = set(self.group_ids().values())
        listing = self.client.call("GET", "/api/v1/users/all") or {}
        for user in listing.get("users", []):
            if user.get("role") == "admin" or user.get("archived_at"):
                continue
            if ours & {group["id"] for group in user.get("groups") or []}:
                continue
            log.warning(
                "in neither %s nor %s, so it sees no Hearth model until an admin adds it: %s (%s)",
                FAMILY,
                KIDS,
                user.get("name"),
                user.get("role"),
            )

    def permissions(self) -> None:
        self.group_ids()  # Family gets the adult rights before the defaults lose them
        current = self.client.call("GET", "/api/v1/users/default/permissions") or {}
        self._write(
            "default permissions",
            "/api/v1/users/default/permissions",
            permissions_payload(current),
        )

    def machine(self) -> None:
        key = self.env.get("HEARTH_BUILD_KEY")
        if not key:
            log.warning("build machine skipped: HEARTH_BUILD_KEY is not set")
            return
        current = self.client.call("GET", "/api/v1/configs/machines") or {}
        connection = machine_connection(key)
        self._write(
            "build machine",
            "/api/v1/configs/machines",
            {
                "MACHINE_CONNECTIONS": merge_connections(
                    current.get("MACHINE_CONNECTIONS") or [], [connection]
                )
            },
        )
        # Lets a chat ask before an agent runs a command outside its allow list (the chat's "Ask" mode).
        chat = self.client.call("GET", "/api/v1/chats/config") or {}
        self._write(
            "tool permissions",
            "/api/v1/chats/config",
            {**chat, "ENABLE_TOOL_PERMISSIONS": True},
        )
        if not self.dry_run:
            self._verify_machine(connection)

    def _verify_machine(self, connection: dict) -> None:
        try:
            self.client.call("POST", "/api/v1/configs/machines/verify", connection)
        except ConfigureError as error:
            log.warning(
                "saved, but the build sandbox is not reachable yet (%s); start it with "
                "scripts/hearth.sh build-sandbox up",
                error,
            )

    def sign_in(self) -> None:
        """The database settings of Hearth behind the home gate, then what the gate's sign-in would change."""
        current = self.client.call("GET", "/api/v1/auths/admin/config") or {}
        public = (
            self.env.get("HEARTH_PUBLIC_URL")
            if hearth_sign_in.enabled(self.env)
            else None
        )
        changes = hearth_sign_in.settings(current, public)
        if changes:
            # Of the sign-in policy only what changes is sent; the server leaves the rest as it is.
            body = {k: v for k, v in current.items() if k not in SIGN_IN_POLICY_FIELDS}
            answer = self._write(
                "sign-in settings", "/api/v1/auths/admin/config", {**body, **changes}
            )
            if (answer or {}).get("sessions_revoked"):
                self.client.sign_in(
                    self.env["WEBUI_ADMIN_EMAIL"], self.env["WEBUI_ADMIN_PASSWORD"]
                )
        self.report_unmatched()
        self.report_emptied_groups()

    def report_emptied_groups(self) -> None:
        """Name the Hearth groups that lose their members to the gate's group sync; nothing is changed."""
        groups = self.client.call("GET", "/api/v1/groups/") or []
        for name in hearth_sign_in.emptied_groups(groups):
            log.warning(
                "no gate group has this name, so each sign-in takes people out of the Hearth group: %s",
                name,
            )

    def report_unmatched(self) -> None:
        """Name the accounts whose e-mail no gate user has; nothing is changed and no address is printed."""
        path = self.root / hearth_sign_in.USERS_FILE
        emails = hearth_sign_in.gate_emails(path)
        if emails is None:
            log.warning(
                "e-mail report skipped, the gate has no users file yet: %s", path
            )
            return
        listing = self.client.call("GET", "/api/v1/users/all") or {}
        for user in hearth_sign_in.unmatched(listing.get("users", []), emails):
            log.warning(
                "no gate user has the e-mail of this Hearth account: %s (%s)",
                user.get("name"),
                user.get("role"),
            )

    def tools(self) -> None:
        folder = self.root / "hearth/webui/tools"
        if not folder.is_dir():
            log.warning("skipped, not found: %s", folder)
            return
        for source_path in sorted(folder.glob("*.py")):
            tool_id = source_path.stem
            family_id = self.group_ids()[FAMILY]
            form = tool_form(tool_id, source_path.read_text(), family_id)
            exists = self.client.call(
                "GET", f"/api/v1/tools/id/{tool_id}", allow_404=True
            )
            route = (
                f"/api/v1/tools/id/{tool_id}/update"
                if exists
                else "/api/v1/tools/create"
            )
            self._write(f"tool {tool_id}", route, form)
            self._write(
                f"access to tool {tool_id}",
                f"/api/v1/tools/id/{tool_id}/access/update",
                {"access_grants": form["access_grants"]},
            )
            valves = load_json(folder / f"{tool_id}.valves.json")
            if valves is not None:
                self._write(
                    f"valves {tool_id}",
                    f"/api/v1/tools/id/{tool_id}/valves/update",
                    substitute(valves, self.env),
                )

    def models(self) -> None:
        folder = self.root / "hearth/webui/models"
        if not folder.is_dir():
            log.warning("skipped, not found: %s", folder)
            return
        for path in sorted(folder.glob("*.json")):
            body = model_form(json.loads(path.read_text()), self.group_ids())
            query = urllib.parse.urlencode({"id": body["id"]})
            exists = self.client.call(
                "GET", f"/api/v1/models/model?{query}", allow_404=True
            )
            route = "/api/v1/models/model/update" if exists else "/api/v1/models/create"
            self._write(f"model {body['id']}", route, body)
            self._write(
                f"access to model {body['id']}",
                "/api/v1/models/model/access/update",
                {"id": body["id"], "access_grants": body["access_grants"]},
            )


def _create_test_user(client: Client, target: Path, group: str) -> str:
    """Add a plain (non-admin) account, save its login to `target` (mode 600) and return its id.

    The login goes to a file kept out of git, so the admin password never leaves .env.
    """
    name, email = TEST_ACCOUNTS[group]
    password = secrets.token_urlsafe(18)
    created = client.call(
        "POST",
        "/api/v1/auths/add",
        {"name": name, "email": email, "password": password, "role": "user"},
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(f"HEARTH_TEST_EMAIL={email}\nHEARTH_TEST_PASSWORD={password}\n")
    log.info("test user: created, login saved to %s", target)
    return created["id"]


def _saved_user_id(client: Client, target: Path) -> str:
    """The id of the account whose login `target` holds."""
    match = re.search(
        r"^HEARTH_TEST_EMAIL=(.+)$", target.read_text(), flags=re.MULTILINE
    )
    email = match.group(1).strip().lower() if match else ""
    listing = client.call("GET", "/api/v1/users/all") or {}
    for user in listing.get("users", []):
        if str(user.get("email", "")).lower() == email:
            return user["id"]
    raise ConfigureError(
        f"no account for the login in {target}; delete the file and run again"
    )


def ensure_test_user(
    client: Client, target: Path, group_ids: dict[str, str], group: str
) -> None:
    """Make sure the test account saved in `target` exists and is in `group` and not the other."""
    if target.exists():
        log.info("test user: %s already exists", target)
        user_id = _saved_user_id(client, target)
    else:
        user_id = _create_test_user(client, target, group)
    for name, group_id in group_ids.items():
        action = "add" if name == group else "remove"
        client.call(
            "POST",
            f"/api/v1/groups/id/{group_id}/users/{action}",
            {"user_ids": [user_id]},
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read and print the changes, secrets as ***",
    )
    parser.add_argument(
        "--only",
        action="append",
        choices=STEPS,
        help="run only this step (repeatable); default all",
    )
    parser.add_argument(
        "--test-user",
        type=Path,
        metavar="FILE",
        help="also create a non-admin test account in Family, login saved to FILE (mode 600)",
    )
    parser.add_argument(
        "--kid-test-user",
        type=Path,
        metavar="FILE",
        help="also create a test account in Kids, login saved to FILE (mode 600)",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="repository root (default: this checkout)",
    )
    return parser.parse_args(argv)


def run(applier: Applier, steps: list[str]) -> None:
    for step in STEPS:
        if step not in steps:
            continue
        if step in ("images", "videos"):
            applier.connections(step)
        else:
            getattr(applier, step.replace("-", "_"))()


def apply(applier: Applier, args: argparse.Namespace) -> None:
    """The chosen steps, then the test accounts, then the accounts left in neither group."""
    steps = args.only or [
        step
        for step in STEPS
        if step != "sign-in" or hearth_sign_in.enabled(applier.env)
    ]
    run(applier, steps)
    if not applier.dry_run:
        for target, group in ((args.test_user, FAMILY), (args.kid_test_user, KIDS)):
            if target:
                ensure_test_user(applier.client, target, applier.group_ids(), group)
    if {"groups", "models"} & set(steps):
        applier.report_ungrouped()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    args = parse_args(argv)
    env = with_app_links(with_secret_files(dict(os.environ)))
    needed = ("HEARTH_PUBLIC_URL", "WEBUI_ADMIN_EMAIL", "WEBUI_ADMIN_PASSWORD")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        log.error("set in the environment: %s", ", ".join(missing))
        return 2
    client = Client(env["HEARTH_PUBLIC_URL"])
    if hearth_sign_in.enabled(env):
        secret = hearth_sign_in.read_secret(args.root)
        if not secret:
            log.error("HEARTH_SSO=1 and %s is missing", hearth_sign_in.SECRET_FILE)
            return 1
        client = Client(hearth_sign_in.direct_url(env))
        client.sign_in_headers = hearth_sign_in.gate_headers(
            env["WEBUI_ADMIN_EMAIL"], secret
        )
    try:
        client.sign_in(env["WEBUI_ADMIN_EMAIL"], env["WEBUI_ADMIN_PASSWORD"])
        apply(Applier(client, args.root, env, args.dry_run), args)
    except ConfigureError as error:
        log.error("failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
