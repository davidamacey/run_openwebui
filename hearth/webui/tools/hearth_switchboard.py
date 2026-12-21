"""
title: Hearth Switchboard
description: See which image and video models are ready, and turn them on or off.
version: 0.1.0
"""

import aiohttp
from pydantic import BaseModel, Field

CREATIVE_KINDS = ("image", "video")
STATE_WORDS = {
    "ready": "ready",
    "loading": "loading",
    "stopped": "off",
    "unloading": "turning off",
    "unavailable": "unavailable",
    "error": "has a problem",
}


class _GatewayError(Exception):
    """A problem to tell the user, in a sentence."""


class Tools:
    class Valves(BaseModel):
        gateway_url: str = Field(
            "http://hearth-gateway:8000", description="Hearth gateway base URL"
        )
        api_key: str = Field(
            "", description="Hearth API key (bearer token for the gateway)"
        )
        timeout_s: int = Field(10, description="Seconds to wait for the gateway")

    def __init__(self):
        self.valves = self.Valves()

    async def list_creative_models(self, __event_emitter__=None) -> str:
        """
        List the image and video models, whether each is ready, loading, off or unavailable, and on which GPU.
        """
        try:
            models = await self._creative_models()
        except _GatewayError as err:
            return str(err)
        if not models:
            return "No image or video models are set up."
        return "\n".join(self._describe(m) for m in models)

    async def turn_on_model(self, model: str, __event_emitter__=None) -> str:
        """
        Start loading an image or video model now, so the next picture or video is quick.
        :param model: The model id or name, or just "image" or "video" for the default one.
        """
        try:
            self._require_key()
            target = self._resolve(model, await self._creative_models())
            if not target["available"]:
                reason = target.get("reason") or "it is not available"
                return await self._done(
                    __event_emitter__,
                    f"{target['name']} cannot be turned on: {reason}.",
                )
            if target.get("state") == "ready":
                return await self._done(
                    __event_emitter__, f"{target['name']} is already ready."
                )
            expected = target.get("expected_load_s")
            wait = f" It usually takes about {expected} seconds." if expected else ""
            await self._status(
                __event_emitter__, f"Loading {target['name']} on the GPU.{wait}", False
            )
            status, _ = await self._request(
                "POST", f"/v1/hearth/models/{target['id']}/load"
            )
            if status not in (200, 202):
                raise _GatewayError(
                    f"Could not start {target['name']} (the gateway answered {status})."
                )
        except _GatewayError as err:
            return await self._done(__event_emitter__, str(err))
        return await self._done(
            __event_emitter__, f"{target['name']} is loading.{wait}"
        )

    async def turn_off_model(self, model: str) -> str:
        """
        Unload an image or video model to free the GPU for others.
        :param model: The model id or name, or just "image" or "video" for the default one.
        """
        try:
            self._require_key()
            target = self._resolve(model, await self._creative_models())
            status, _ = await self._request(
                "POST", f"/v1/hearth/models/{target['id']}/unload"
            )
        except _GatewayError as err:
            return str(err)
        if status == 409:
            return f"{target['name']} is still making a video, so it cannot be turned off yet."
        if status not in (200, 202, 204):
            return (
                f"Could not turn off {target['name']} (the gateway answered {status})."
            )
        return f"{target['name']} is being turned off."

    def _require_key(self):
        if not self.valves.api_key:
            raise _GatewayError(
                "The Hearth API key is not set in this tool's settings (Valves), so I cannot reach the models."
            )

    async def _status(self, emitter, text, done):
        if emitter:
            await emitter(
                {"type": "status", "data": {"description": text, "done": done}}
            )

    async def _done(self, emitter, text):
        await self._status(emitter, text, True)
        return text

    async def _request(self, method, path):
        self._require_key()
        url = self.valves.gateway_url.rstrip("/") + path
        headers = {"Authorization": f"Bearer {self.valves.api_key}"}
        timeout = aiohttp.ClientTimeout(total=self.valves.timeout_s)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.request(method, url, headers=headers) as resp,
            ):
                body = await resp.json(content_type=None) if resp.status < 400 else None
                return resp.status, body
        except (TimeoutError, aiohttp.ClientError):
            raise _GatewayError(
                "The model controller is not answering right now. Please try again in a minute."
            ) from None

    async def _creative_models(self):
        status, body = await self._request("GET", "/v1/hearth/status")
        if status in (401, 403):
            raise _GatewayError(
                "The Hearth API key was refused, so I cannot reach the models."
            )
        if status != 200 or not isinstance(body, dict):
            raise _GatewayError(
                "The model controller gave an unexpected answer. Please try again in a minute."
            )
        return [m for m in body.get("models", []) if m.get("kind") in CREATIVE_KINDS]

    @staticmethod
    def _describe(m):
        state = STATE_WORDS.get(m.get("state"), str(m.get("state")))
        parts = [f"{m['name']} ({m['kind']}): {state}"]
        if m.get("state") in ("ready", "loading") and m.get("gpu") is not None:
            parts.append(f"on GPU {m['gpu']}")
        if not m.get("available") and m.get("reason"):
            parts.append(m["reason"])
        if m.get("busy"):
            parts.append("busy right now")
        return ", ".join(parts)

    @staticmethod
    def _resolve(wanted, models):
        key = (wanted or "").strip().lower()
        if key in CREATIVE_KINDS:
            of_kind = [m for m in models if m["kind"] == key]
            usable = [m for m in of_kind if m.get("available")]
            usable.sort(key=lambda m: m.get("state") not in ("ready", "loading"))
            if usable:
                return usable[0]
            if of_kind:
                return of_kind[0]
            raise _GatewayError(f"There is no {key} model set up.")
        for m in models:
            if key in (m["id"].lower(), m["name"].lower()):
                return m
        known = ", ".join(m["id"] for m in models) or "none"
        raise _GatewayError(
            f'I do not know a model called "{wanted}". The models are: {known}.'
        )
