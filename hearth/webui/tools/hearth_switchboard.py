"""
title: Hearth Switchboard
description: Speak text aloud, make named voices, see which models are ready, and turn them on or off.
version: 0.4.0
"""

import asyncio
import re
from pathlib import Path

import aiohttp
from fastapi import HTTPException
from pydantic import BaseModel, Field

CREATIVE_KINDS = ("image", "video", "speech", "transcription", "sound")
MAX_SPEECH_CHARS = 4000
MB = 1024 * 1024
MAX_AUDIO_BYTES = 25 * MB
UUID_RE = re.compile(r"^[0-9a-fA-F-]{32,40}$")
STATE_WORDS = {
    "ready": "ready",
    "loading": "loading",
    "stopped": "off",
    "unloading": "turning off",
    "unavailable": "unavailable",
    "error": "has a problem",
}


async def _read_bounded(resp, limit: int) -> bytes:
    """The whole body, stopping once it is longer than `limit` (the caller sees limit + 1 bytes and refuses it).

    aiohttp's `content.read(n)` returns only the bytes that have arrived so far, so a large file would be cut.
    """
    body = bytearray()
    async for chunk in resp.content.iter_chunked(65536):
        body += chunk
        if len(body) > limit:
            return bytes(body[: limit + 1])
    return bytes(body)


class _GatewayError(Exception):
    """A problem to tell the user, in a sentence."""


class _UnknownVoice(_GatewayError):
    """The voice service does not know the requested voice."""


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
            "http://open_speakers-backend:8080",
            description="Base URL of the OpenSpeakers service: /v1/audio/speech, /v1/audio/voices and /api/voices",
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
        List the image, video, voice and music or sound models, whether each is ready, loading, off or unavailable, and on which GPU.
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
        self,
        text: str,
        voice: str = "",
        model: str = "",
        __request__=None,
        __user__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ):
        """
        Read text aloud: makes an audio file, saves it to the user's media library and plays it in the chat.
        :param text: The words to speak.
        :param voice: Optional voice name or id, including a saved (cloned) voice by name (see list_voices). Leave empty for the default voice.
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
        saved = None
        try:
            self._require_key()
            speech = [m for m in await self._creative_models() if m["kind"] == "speech"]
            saved = await self._saved_voice(voice)
            target = self._speech_model(speech, model, saved)
            await self._status(
                __event_emitter__, f"Making the voice with {target['name']}.", False
            )
            if saved:
                voice_id, voice_name = str(saved["id"]), saved["name"]
            elif voice:
                voice_id, voice_name = await self._preset_voice(target["id"], voice)
            else:
                voice_id = voice_name = self.valves.default_voice
            audio, seconds = await self._speak(target["id"], text, voice_id)
            meta = {
                "kind": "audio",
                "model": target["id"],
                "prompt": text,
                "voice": voice_name,
            }
            if seconds is not None:
                meta["seconds"] = seconds
            self._link_to_message(meta, __metadata__, __chat_id__, __message_id__)
            stored = await self._store(__request__, __user__, audio, meta)
        except _UnknownVoice:
            if saved:
                return await self._done(
                    __event_emitter__,
                    f'The saved voice "{saved["name"]}" does not work with {target["name"]}. Please try another voice model.',
                )
            known = await self._voice_lines()
            return await self._done(
                __event_emitter__,
                f'I do not know a voice called "{voice}". The voices are:\n{known}',
            )
        except _GatewayError as err:
            return await self._done(__event_emitter__, str(err))
        await self._show([stored], meta, __event_emitter__)
        await self._status(__event_emitter__, "The audio is ready.", True)
        return f"The spoken audio is saved as {stored.get('name')} and playing in the chat, made with {target['name']}."

    def _speech_model(self, speech, model, saved):
        """The model to speak with: the one named, else one that can copy voices for a saved voice, else the default."""
        cloners = self._cloners(speech)
        if saved and not model and cloners:
            target = self._first_usable(cloners)
        else:
            target = self._resolve(model or "speech", speech)
        if not target["available"]:
            reason = target.get("reason") or "it is not available"
            raise _GatewayError(f"{target['name']} cannot speak right now: {reason}.")
        if saved and target not in cloners:
            raise _GatewayError(
                f'"{saved["name"]}" is a saved voice, and {target["name"]} cannot use one. '
                "Leave the model empty, or pick one that can copy voices."
            )
        return target

    @staticmethod
    def _cloners(models):
        return [m for m in models if "voice-cloning" in (m.get("capabilities") or [])]

    @staticmethod
    def _link_to_message(meta, metadata, chat_id, message_id):
        """Tie a saved file to its chat message when both ids are known (temporary and channel chats have none)."""
        ids = metadata or {}
        chat_id = chat_id or ids.get("chat_id")
        message_id = message_id or ids.get("message_id")
        if chat_id and message_id:
            meta.update({"chat_id": chat_id, "message_id": message_id})

    async def _show(self, stored, meta, emitter):
        """Put saved audio files on the chat message, where the page plays them with the person's own sign-in."""
        files = [{"type": "audio", **file} for file in stored]
        # A page showing a saved chat replaces the message's files with what it is sent, so send all of them.
        every = await self._add_to_message(meta, files)
        if emitter:
            await emitter(
                {"type": "chat:message:files", "data": {"files": every or files}}
            )

    async def _add_to_message(self, meta, files):
        """Keep the files with a saved chat's message; returns all of its files, else None."""
        from open_webui.models.chats import Chats
        from open_webui.utils.chat_id import is_saved_chat_id

        chat_id, message_id = meta.get("chat_id"), meta.get("message_id")
        if not (message_id and is_saved_chat_id(chat_id)):
            return None
        return await Chats.add_message_files_by_id_and_message_id(
            chat_id, message_id, files
        )

    async def _store(self, request, user, audio, meta, **kind):
        try:
            return await self._store_audio(request, user, audio, meta, **kind)
        except (OSError, ValueError, HTTPException):
            raise _GatewayError(
                "I made the audio but could not save it. Please try again in a minute."
            ) from None

    async def _store_audio(
        self, request, user, audio, metadata, content_type="audio/mpeg", name="speech"
    ):
        """Save audio through Open WebUI's own upload (the one images and videos use); returns the file dict with its url."""
        from open_webui.models.users import UserModel
        from open_webui.routers.images import upload_image
        from open_webui.utils.chat_id import is_saved_chat_id

        metadata = dict(metadata)
        if not is_saved_chat_id(metadata.get("chat_id")):
            metadata.pop("chat_id", None)
            metadata.pop("message_id", None)
        fields = UserModel.model_fields
        person = UserModel(**{k: v for k, v in (user or {}).items() if k in fields})
        _, file = await upload_image(
            request, audio, content_type, metadata, person, name=name
        )
        return file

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
                if resp.status == 400:
                    raise _UnknownVoice(voice)
                if resp.status >= 400:
                    raise _GatewayError(
                        "The voice service could not make the audio right now (it may be busy or off). Please try again in a minute."
                    )
                audio = await _read_bounded(resp, MAX_AUDIO_BYTES)
                seconds = self._seconds(resp.headers.get("X-Audio-Seconds"))
        except (TimeoutError, aiohttp.ClientError):
            raise _GatewayError(
                "The voice service is not answering right now. Please try again in a minute."
            ) from None
        if not audio or len(audio) > MAX_AUDIO_BYTES:
            raise _GatewayError("The voice service returned no usable audio.")
        return audio, seconds

    @staticmethod
    def _seconds(value):
        try:
            return float(value) if value else None
        except ValueError:
            return None

    async def list_models(self, kind: str = "", __event_emitter__=None) -> str:
        """
        List every model (chat, image, video, voice, documents) with its status, what it can do, what it is best for and whether it is ready.
        Use this to advise which model fits a task.
        :param kind: Optional filter: chat, image, video, speech, sound, transcription, audio-processing or document. Leave empty for all.
        """
        wanted = (kind or "").strip().lower()
        try:
            models = await self._all_models()
        except _GatewayError as err:
            return str(err)
        kinds = sorted({m.get("kind", "") for m in models})
        if wanted and wanted not in kinds:
            return f'There is no kind "{kind}". The kinds are: {", ".join(kinds)}.'
        shown = [m for m in models if not wanted or m.get("kind") == wanted]
        return "\n".join(self._card(m) for m in shown) or "No models are set up."

    async def list_voices(self, __event_emitter__=None) -> str:
        """
        List the voices the speech service can use now, including voices cloned from family recordings.
        """
        try:
            self._require_key()
            return await self._voice_lines()
        except _GatewayError as err:
            return str(err)

    async def clone_voice(
        self,
        name: str,
        file_id: str = "",
        transcript: str = "",
        model: str = "",
        confirmed_own_voice: bool = False,
        __files__=None,
        __user__=None,
        __event_emitter__=None,
    ) -> str:
        """
        Make a new named voice from an audio recording the user uploaded in this chat, so it can be used with generate_speech.
        First ask the user to confirm that the recording is their own voice, or that the speaker has given permission, and only then set confirmed_own_voice to true.
        :param name: The name for the new voice.
        :param file_id: The id of the uploaded recording (see list_chat_files). Leave empty if the chat has exactly one audio file.
        :param transcript: Optional exact words spoken in the recording; it is detected automatically when left empty.
        :param model: Optional voice model id or name that can clone voices. Leave empty for the default one.
        :param confirmed_own_voice: True only after the user confirmed the voice is their own or that they have permission.
        """
        if not confirmed_own_voice:
            return (
                "Before I can copy a voice I need the user to confirm it is their own voice, "
                "or that the speaker gave permission. Please ask them, then try again."
            )
        name = (name or "").strip()
        if not name:
            return "The new voice needs a name."
        try:
            self._require_key()
            voices = [m for m in await self._all_models() if m["kind"] == "speech"]
            cloners = self._cloners(voices)
            if not cloners:
                return "None of the voice models can do voice cloning right now."
            target = (
                self._resolve(model, cloners) if model else self._first_usable(cloners)
            )
            chat_file = await self._pick_audio_file(file_id, __files__, __user__)
            await self._status(__event_emitter__, f"Making the voice {name}.", False)
            await self._upload_voice(target["id"], name, transcript, chat_file)
        except _GatewayError as err:
            return await self._done(__event_emitter__, str(err))
        return await self._done(
            __event_emitter__,
            f'The voice "{name}" was created with {target["name"]}. '
            "It takes a short while to prepare, then use it with generate_speech.",
        )

    async def _pick_audio_file(
        self, file_id, chat_files, user, max_bytes=MAX_AUDIO_BYTES
    ):
        """The recording to use: the one named by id or file name, else the only attached file."""
        attached = [f for f in chat_files or [] if f.get("id")]
        key = (file_id or "").strip().lower()
        named = [
            f
            for f in attached
            if key in (f["id"].lower(), str(f.get("name", "")).lower())
        ]
        if named:
            wanted = named[0]["id"]
        elif key:
            wanted = file_id
        elif len(attached) == 1:
            wanted = attached[0]["id"]
        elif attached:
            names = ", ".join(str(f.get("name") or f["id"]) for f in attached)
            raise _GatewayError(
                f"Several files are attached ({names}). Please tell me which recording to use, by name."
            )
        else:
            wanted = ""
        found = (
            await self._read_chat_file(wanted, chat_files, user, max_bytes)
            if wanted
            else None
        )
        if found is None:
            raise _GatewayError(
                "I could not find that recording. Please attach or upload the audio file in this chat and try again."
            )
        return found

    async def _read_chat_file(
        self, file_id, chat_files, user, max_bytes=MAX_AUDIO_BYTES
    ):
        """(filename, content_type, bytes) of a file the user uploaded in this chat, else None."""
        from open_webui.models.files import Files
        from open_webui.storage.provider import Storage

        if not any(f.get("id") == file_id for f in chat_files or []):
            return None
        record = await Files.get_file_by_id(file_id)
        if record is None or record.user_id != (user or {}).get("id"):
            return None
        path = Path(Storage.get_file(record.path))
        size = (await asyncio.to_thread(path.stat)).st_size
        if size > max_bytes:
            raise _GatewayError(
                f"That recording is too large to send (the limit is {max_bytes // MB} MB)."
            )
        data = await asyncio.to_thread(path.read_bytes)
        content_type = (record.meta or {}).get("content_type") or "audio/wav"
        return record.filename, content_type, data

    async def _upload_voice(self, model_id, name, transcript, chat_file):
        filename, content_type, data = chat_file
        form = aiohttp.FormData()
        form.add_field("name", name)
        form.add_field("model_id", model_id)
        form.add_field("reference_text", transcript or "")
        form.add_field(
            "reference_audio", data, filename=filename, content_type=content_type
        )
        url = self.valves.speech_url.rstrip("/") + "/api/voices"
        headers = {"Authorization": f"Bearer {self.valves.api_key}"}
        timeout = aiohttp.ClientTimeout(total=self.valves.speech_timeout_s)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.post(url, data=form, headers=headers) as resp,
            ):
                if resp.status >= 400:
                    raise _GatewayError(
                        "The voice service could not use that recording. "
                        "Please try a clear WAV, MP3, FLAC, M4A or OGG file of a few seconds to a minute."
                    )
        except (TimeoutError, aiohttp.ClientError):
            raise _GatewayError(
                "The voice service is not answering right now. Please try again in a minute."
            ) from None

    async def _voice_lines(self):
        status, body = await self._request(
            "GET", "/v1/audio/voices", base=self.valves.speech_url
        )
        if status in (401, 403):
            raise _GatewayError(
                "The Hearth API key was refused, so I cannot reach the voices."
            )
        if status != 200 or not isinstance(body, dict):
            raise _GatewayError(
                "The voice service is not answering right now. Please try again in a minute."
            )
        cloned = {str(v.get("id")): v for v in await self._saved_voices()}
        lines = []
        for voice in sorted(
            body.get("voices", []), key=lambda v: str(v.get("id")) not in cloned
        ):
            made = cloned.get(str(voice.get("id")))
            tag = f" (cloned, for {made.get('model_id')})" if made else ""
            lines.append(f"{voice.get('name') or voice.get('id')}{tag}")
        return "\n".join(lines) or "No voices are set up."

    async def _preset_voice(self, model_id, wanted):
        """(id, name) of this model's preset voice called `wanted`, any capitals; `wanted` as said if none is."""
        try:
            status, body = await self._request(
                "GET", f"/api/voices/builtin/{model_id}", base=self.valves.speech_url
            )
        except _GatewayError:
            return wanted, wanted
        key = wanted.strip().casefold()
        for voice in body if status == 200 and isinstance(body, list) else []:
            names = str(voice.get("id")), str(voice.get("name", ""))
            if key in (n.casefold() for n in names):
                return names[0], names[1] or names[0]
        return wanted, wanted

    async def _saved_voices(self):
        """The saved (cloned) voices; empty when the list cannot be read, so preset names still work."""
        try:
            status, body = await self._request(
                "GET", "/api/voices", base=self.valves.speech_url
            )
        except _GatewayError:
            return []
        if status != 200 or not isinstance(body, dict):
            return []
        return body.get("voices", [])

    async def _saved_voice(self, wanted):
        """The saved voice with this name or id (any capitals, newest first), else None."""
        key = (wanted or "").strip().casefold()
        found = [
            v
            for v in (await self._saved_voices() if key else [])
            if key in (str(v.get("id")).casefold(), str(v.get("name", "")).casefold())
        ]
        return max(found, key=lambda v: str(v.get("created_at", ""))) if found else None

    @staticmethod
    def _first_usable(models):
        usable = [m for m in models if m.get("available")] or models
        usable.sort(key=lambda m: m.get("state") not in ("ready", "loading"))
        return usable[0]

    @staticmethod
    def _card(m):
        state = STATE_WORDS.get(m.get("state"), str(m.get("state")))
        parts = [f"{m['name']} [{m['id']}] ({m.get('kind')}): {state}"]
        if m.get("state") in ("ready", "loading") and m.get("gpu") is not None:
            parts.append(f"on GPU {m['gpu']}")
        if not m.get("available", True) and m.get("reason"):
            parts.append(m["reason"])
        if m.get("capabilities"):
            parts.append("can: " + ", ".join(m["capabilities"]))
        if m.get("summary"):
            parts.append(m["summary"])
        if m.get("best_for"):
            parts.append("Best for: " + m["best_for"])
        return "; ".join(parts)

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

    async def _request(self, method, path, base=None):
        self._require_key()
        url = (base or self.valves.gateway_url).rstrip("/") + path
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
        return [m for m in await self._all_models() if m.get("kind") in CREATIVE_KINDS]

    async def _all_models(self):
        status, body = await self._request("GET", "/v1/hearth/status")
        if status in (401, 403):
            raise _GatewayError(
                "The Hearth API key was refused, so I cannot reach the models."
            )
        if status != 200 or not isinstance(body, dict):
            raise _GatewayError(
                "The model controller gave an unexpected answer. Please try again in a minute."
            )
        return body.get("models", [])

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
