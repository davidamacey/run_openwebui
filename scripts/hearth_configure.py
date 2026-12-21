#!/usr/bin/env python3
"""Apply the Hearth settings that Open WebUI keeps in its database, through its admin API.

Image and video connections, speech (read aloud), default permissions, workspace tools (with
their valves), model presets and the Hearth Build machine have no env form in Open WebUI v0.14.3
(or are read on the first boot only), so this script signs in as the admin and sets them. It is
idempotent: run it again after any change. Standard library only, so it runs with
``python3 -I scripts/hearth_configure.py`` anywhere.

Input files (a missing one is reported and skipped):
  hearth/generated/webui-connections.json   {"images": <ImagesConfig>, "videos": <VideosConfig>,
                                             "speech": {"url", "key", "model", "voice"}}
  hearth/webui/tools/<id>.py                a tool; <id>.valves.json holds its valves
  hearth/webui/models/<id>.json             a model preset (the ModelForm body)

Environment: HEARTH_PUBLIC_URL, WEBUI_ADMIN_EMAIL, WEBUI_ADMIN_PASSWORD, HEARTH_API_KEY, and
HEARTH_BUILD_KEY for the build machine (without it that step is skipped).
Secrets are never printed; --dry-run shows them as ***.

Endpoints (Open WebUI v0.14.3, backend/open_webui/routers): auths.py /signin, images.py
/config and /config/update, videos.py /config and /config/update, audio/__init__.py /config
and /config/update, users.py /default/permissions, tools.py /create, /id/{id},
/id/{id}/update, /id/{id}/valves/update, models.py /create, /model, /model/update,
configs.py /machines and /machines/verify, chats.py /config.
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

log = logging.getLogger("hearth_configure")

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_S = 30
OWN_PREFIX = "hearth-"
STEPS = ("images", "videos", "speech", "permissions", "tools", "models", "machine")
# compose/hearth-build.yaml: the sandbox's name on the network Open WebUI shares with it
MACHINE_URL = "http://hearth-build:8000"
PUBLIC_READ = {"principal_type": "user", "principal_id": "*", "permission": "read"}
PLACEHOLDER = re.compile(r"\$\{([A-Z0-9_]+)\}")
SECRET_ENV = ("HEARTH_API_KEY", "WEBUI_ADMIN_PASSWORD", "HEARTH_BUILD_KEY")
OPTIONAL_ENV = (
    "OPENSPEAKERS_API_TOKEN",
)  # OpenSpeakers needs no token on the Hearth network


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


def mask(value: Any, secrets: list[str]) -> Any:
    """Copy of a JSON value with secret values and every non-empty 'key' or '..._API_KEY' field shown as ***."""
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "***")
        return value
    if isinstance(value, list):
        return [mask(item, secrets) for item in value]
    if isinstance(value, dict):
        return {
            k: "***"
            if (k == "key" or k.endswith("API_KEY")) and isinstance(v, str) and v
            else mask(v, secrets)
            for k, v in value.items()
        }
    return value


def connections_payload(kind: str, current: dict, generated: dict) -> dict:
    """ImagesConfig or VideosConfig body: generated values over current ones, connections merged."""
    field = "IMAGE_CONNECTIONS" if kind == "images" else "VIDEO_CONNECTIONS"
    body = {**current, **{k: v for k, v in generated.items() if k != field}}
    body[field] = merge_connections(
        current.get(field) or [], generated.get(field) or []
    )
    return body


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


def permissions_payload(current: dict) -> dict:
    """The default permissions with image and video generation switched on for everyone."""
    body = json.loads(json.dumps(current))
    features = body.setdefault("features", {})
    features["image_generation"] = True
    features["video_generation"] = True
    return body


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


def tool_form(tool_id: str, source: str) -> dict:
    """ToolForm body (models/tools.py); without a public-read grant non-admins cannot see it."""
    return {
        "id": tool_id,
        "name": _frontmatter(source, "title") or tool_id,
        "content": source,
        "meta": {"description": _frontmatter(source, "description") or ""},
        "access_grants": [dict(PUBLIC_READ)],
    }


def model_form(body: dict) -> dict:
    """ModelForm body (models/models.py); a preset without grants is readable by everyone."""
    form = dict(body)
    if form.get("access_grants") is None:
        form["access_grants"] = [dict(PUBLIC_READ)]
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
        self._open = opener or urllib.request.urlopen

    def call(
        self, method: str, path: str, body: Any = None, allow_404: bool = False
    ) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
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
        result = self.call(
            "POST", "/api/v1/auths/signin", {"email": email, "password": password}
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

    def _write(self, label: str, path: str, body: Any) -> None:
        if self.dry_run:
            shown = json.dumps(mask(body, self.secrets), indent=2, sort_keys=True)
            log.info("would POST %s (%s)\n%s", path, label, shown)
            return
        log.info("%s: POST %s", label, path)
        self.client.call("POST", path, body)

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

    def permissions(self) -> None:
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

    def tools(self) -> None:
        folder = self.root / "hearth/webui/tools"
        if not folder.is_dir():
            log.warning("skipped, not found: %s", folder)
            return
        for source_path in sorted(folder.glob("*.py")):
            tool_id = source_path.stem
            form = tool_form(tool_id, source_path.read_text())
            exists = self.client.call(
                "GET", f"/api/v1/tools/id/{tool_id}", allow_404=True
            )
            route = (
                f"/api/v1/tools/id/{tool_id}/update"
                if exists
                else "/api/v1/tools/create"
            )
            self._write(f"tool {tool_id}", route, form)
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
            body = model_form(json.loads(path.read_text()))
            query = urllib.parse.urlencode({"id": body["id"]})
            exists = self.client.call(
                "GET", f"/api/v1/models/model?{query}", allow_404=True
            )
            route = "/api/v1/models/model/update" if exists else "/api/v1/models/create"
            self._write(f"model {body['id']}", route, body)


def ensure_test_user(client: Client, target: Path) -> None:
    """Create a plain (non-admin) account for the family test unless `target` already holds one.

    The login goes to `target` (mode 600, kept out of git) so the admin password never leaves .env.
    """
    if target.exists():
        log.info("test user: %s already exists", target)
        return
    email = "family-test@hearth.invalid"  # public-scan: ok (placeholder, not a mailbox)
    password = secrets.token_urlsafe(18)
    client.call(
        "POST",
        "/api/v1/auths/add",
        {"name": "Family test", "email": email, "password": password, "role": "user"},
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(f"HEARTH_TEST_EMAIL={email}\nHEARTH_TEST_PASSWORD={password}\n")
    log.info("test user: created, login saved to %s", target)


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
        help="also create a non-admin test account and save its login to FILE (mode 600)",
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
            getattr(applier, step)()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    args = parse_args(argv)
    env = dict(os.environ)
    needed = ("HEARTH_PUBLIC_URL", "WEBUI_ADMIN_EMAIL", "WEBUI_ADMIN_PASSWORD")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        log.error("set in the environment: %s", ", ".join(missing))
        return 2
    client = Client(env["HEARTH_PUBLIC_URL"])
    try:
        client.sign_in(env["WEBUI_ADMIN_EMAIL"], env["WEBUI_ADMIN_PASSWORD"])
        run(Applier(client, args.root, env, args.dry_run), args.only or list(STEPS))
        if args.test_user and not args.dry_run:
            ensure_test_user(client, args.test_user)
    except ConfigureError as error:
        log.error("failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
