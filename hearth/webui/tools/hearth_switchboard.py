"""
title: Hearth Switchboard
description: Speak text aloud, see which image, video and voice models are ready, and turn them on or off.
version: 0.1.0
"""

import base64
import html

import aiohttp
from pydantic import BaseModel, Field

CREATIVE_KINDS = ("image", "video", "speech")
MAX_SPEECH_CHARS = 4000
MAX_AUDIO_BYTES = 25 * 1024 * 1024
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
        speech_url: str = Field(
            "http://hearth-swap:8080",
            description="Base URL that serves /v1/audio/speech (llama-swap or OpenSpeakers)",
        )
        default_voice: str = Field(
            "alloy", description="Voice sent when the user does not name one"
        )
        speech_timeout_s: int = Field(
            180, description="Seconds to wait for a voice (covers a cold model load)"
        )

    def __init__(self):
        self.valves = self.Valves()

    async def list_creative_models(self, __event_emitter__=None) -> str:
        """
        List the image, video and voice models, whether each is ready, loading, off or unavailable, and on which GPU.
        """
        try:
            models = await self._creative_models()
        except _GatewayError as err:
            return str(err)
        if not models:
            return "No image, video or voice models are set up."
        return "\n".join(self._describe(m) for m in models)

    async def turn_on_model(self, model: str, __event_emitter__=None) -> str:
        """
        Start loading an image, video or voice model now, so the next picture, video or spoken answer is quick.
        :param model: The model id or name, or just "image", "video" or "speech" for the default one.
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
        Unload an image, video or voice model to free the GPU for others.
        :param model: The model id or name, or just "image", "video" or "speech" for the default one.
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

    async def generate_speech(
        self, text: str, voice: str = "", model: str = "", __event_emitter__=None
    ):
        """
        Read text aloud and play it in the chat as spoken audio.
        :param text: The words to speak.
        :param voice: Optional voice name. Leave empty for the default voice.
        :param model: Optional voice model id or name. Leave empty for the default one.
        """
        text = (text or "").strip()
        if not text:
            return await self._done(__event_emitter__, "There is no text to speak.")
        if len(text) > MAX_SPEECH_CHARS:
            return await self._done(
                __event_emitter__,
                f"That is too long to read aloud in one go (the limit is {MAX_SPEECH_CHARS} characters).",
            )
        try:
            self._require_key()
            voices = [m for m in await self._creative_models() if m["kind"] == "speech"]
            target = self._resolve(model or "speech", voices)
            if not target["available"]:
                reason = target.get("reason") or "it is not available"
                return await self._done(
                    __event_emitter__,
                    f"{target['name']} cannot speak right now: {reason}.",
                )
            await self._status(
                __event_emitter__, f"Making the voice with {target['name']}.", False
            )
            audio = await self._speak(
                target["id"], text, voice or self.valves.default_voice
            )
        except _GatewayError as err:
            return await self._done(__event_emitter__, str(err))
        await self._status(__event_emitter__, "The audio is ready.", True)
        from fastapi.responses import HTMLResponse

        data = base64.b64encode(audio).decode()
        page = (
            f'<audio controls style="width:100%" src="data:audio/mpeg;base64,{data}"></audio>'
            f'<p style="font-family:system-ui;font-size:0.8em">{html.escape(text[:200])}</p>'
            "<script>const r=()=>parent.postMessage({type:'iframe:height',height:document.documentElement.scrollHeight},'*');"
            "addEventListener('load',r);</script>"
        )
        return (
            HTMLResponse(content=page, headers={"Content-Disposition": "inline"}),
            f"The spoken audio is playing in the chat, made with {target['name']}.",
        )

    async def _speak(self, model_id, text, voice):
        url = self.valves.speech_url.rstrip("/") + "/v1/audio/speech"
        headers = {"Authorization": f"Bearer {self.valves.api_key}"}
        body = {
            "model": model_id,
            "input": text,
            "voice": voice,
            "response_format": "mp3",
        }
        timeout = aiohttp.ClientTimeout(total=self.valves.speech_timeout_s)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.post(url, json=body, headers=headers) as resp,
            ):
                if resp.status >= 400:
                    raise _GatewayError(
                        "The voice service could not make the audio right now (it may be busy or off). Please try again in a minute."
                    )
                audio = await resp.content.read(MAX_AUDIO_BYTES + 1)
        except (TimeoutError, aiohttp.ClientError):
            raise _GatewayError(
                "The voice service is not answering right now. Please try again in a minute."
            ) from None
        if not audio or len(audio) > MAX_AUDIO_BYTES:
            raise _GatewayError("The voice service returned no usable audio.")
        return audio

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
        known = (
            "; ".join(
                f"{m['id']} ({STATE_WORDS.get(m.get('state'), m.get('state'))})"
                for m in models
            )
            or "none"
        )
        raise _GatewayError(
            f'I do not know a model called "{wanted}". The choices are: {known}.'
        )
