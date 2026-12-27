"""
title: Hearth Conversation
description: Turn a back-and-forth conversation into one audio file, with a voice for each speaker.
version: 0.1.0
"""

import asyncio
import contextlib
import re
from itertools import zip_longest

import aiohttp
from fastapi import HTTPException
from pydantic import BaseModel, Field

# OpenSpeakers' limits for one script (POST /api/tts/script).
MAX_SPEAKERS = 4
MAX_TURNS = 500
MAX_SCRIPT_CHARS = 20000
MB = 1024 * 1024
MAX_CONVERSATION_BYTES = 100 * MB
JOB_FINISHED = ("complete", "failed", "cancelled")
UUID_RE = re.compile(r"^[0-9a-fA-F-]{32,40}$")
VOICE_DOWN = (
    "The voice service is not answering right now. Please try again in a minute."
)
TOO_SLOW = (
    "That is taking longer than I can wait here, so I stopped waiting and cancelled it. "
    "Please try a shorter conversation."
)
TURNS_SHAPE = 'Please give the conversation as a list of turns, each with a "speaker" name and the "text" they say.'


# Open WebUI loads a tool from one source text, so this and the helpers marked "copy" below are copies of
# hearth_switchboard.py; a test keeps them identical.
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


class _TooSlow(_GatewayError):
    """The job did not finish before the deadline."""


class _Script:
    """A checked conversation: speaker names, (speaker index, text) turns and the voice wanted for each speaker."""

    def __init__(self, names, turns, wanted):
        self.names = names
        self.turns = turns
        self.wanted = wanted

    def transcript(self) -> str:
        return "\n".join(f"{self.names[i]}: {text}" for i, text in self.turns)


def _read_turns(turns):
    """(speaker names, [(speaker index, text)]) from the turns the chat model sent; empty turns are dropped."""
    if not isinstance(turns, list):
        raise _GatewayError(TURNS_SHAPE)
    names, index, spoken = [], {}, []
    for number, turn in enumerate(turns, 1):
        turn = turn if isinstance(turn, dict) else {}
        name = str(turn.get("speaker") or "").strip()
        text = str(turn.get("text") or "").strip()
        if not name:
            raise _GatewayError(
                f"Turn {number} needs a speaker name and the text to say."
            )
        if not text:
            continue
        if name.casefold() not in index:
            index[name.casefold()] = len(names)
            names.append(name)
        spoken.append((index[name.casefold()], text))
    return names, spoken


def _read_voices(voices, names):
    """The voice wanted for each speaker ("" when none was chosen)."""
    if voices is not None and not isinstance(voices, dict):
        raise _GatewayError(
            "Please give voices as a map from each speaker's name to a voice name."
        )
    by_speaker = {
        str(k).strip().casefold(): str(v or "").strip()
        for k, v in (voices or {}).items()
    }
    extra = set(by_speaker) - {name.casefold() for name in names}
    if extra:
        raise _GatewayError(
            f'There is a voice for "{min(extra)}", but nobody of that name speaks. '
            f"The speakers are: {', '.join(names)}."
        )
    return [by_speaker.get(name.casefold(), "") for name in names]


def _read_script(turns, voices) -> _Script:
    names, spoken = _read_turns(turns)
    if not spoken:
        raise _GatewayError("There are no turns to speak. Say who says what.")
    if len(names) > MAX_SPEAKERS:
        raise _GatewayError(
            f"A conversation can have at most {MAX_SPEAKERS} speakers; this one has {len(names)}."
        )
    if len(spoken) > MAX_TURNS:
        raise _GatewayError(f"A conversation can have at most {MAX_TURNS} turns.")
    length = sum(len(text) for _, text in spoken)
    if length > MAX_SCRIPT_CHARS:
        raise _GatewayError(
            f"The conversation is {length} characters long; the limit is {MAX_SCRIPT_CHARS} characters."
        )
    return _Script(names, spoken, _read_voices(voices, names))


def _match_voice(wanted, voices):
    """The voice with this id or name (any capitals); the newest of saved voices that share a name."""
    key = wanted.casefold()
    found = [
        v
        for v in voices
        if key
        and key in (str(v.get("id")).casefold(), str(v.get("name", "")).casefold())
    ]
    return max(found, key=lambda v: str(v.get("created_at", ""))) if found else None


def _varied(presets):
    """Preset voices in an order that makes neighbours easy to tell apart: English, female and other in turn."""
    english = [
        p for p in presets if str(p.get("language", "")).startswith("en")
    ] or presets
    female = [p for p in english if p.get("gender") == "female"]
    other = [p for p in english if p.get("gender") != "female"]
    return [p for pair in zip_longest(female, other) for p in pair if p]


def _assign(wanted, saved, presets):
    """[(voice id, voice name)] for every speaker with one model's presets, or None when it cannot voice them all."""
    cast, taken = [None] * len(wanted), set()
    for i, (name, own) in enumerate(zip(wanted, saved, strict=True)):
        chosen = own or (_match_voice(name, presets) if name else None)
        if name and not chosen:
            return None
        if chosen:
            cast[i] = (str(chosen["id"]), str(chosen.get("name") or chosen["id"]))
            taken.add(str(chosen["id"]))
    spare = [p for p in _varied(presets) if str(p["id"]) not in taken]
    for i, entry in enumerate(cast):
        if entry is None:
            if not spare:
                return None
            preset = spare.pop(0)
            cast[i] = (str(preset["id"]), str(preset.get("name") or preset["id"]))
    return cast


def _listed(voices):
    return ", ".join(str(v.get("name") or v.get("id")) for v in voices) or "none"


def _why_no_cast(script, saved, saved_list, candidates, presets):
    """The sentence for a conversation no candidate model can voice; `presets` maps model id to its preset voices."""
    every = [voice for voices in presets.values() for voice in voices]
    for name, own in zip(script.wanted, saved, strict=True):
        if name and not own and not _match_voice(name, every):
            return (
                f'I do not know a voice called "{name}". Saved voices: {_listed(saved_list)}. '
                f"Preset voices: {_listed(every)}."
            )
    models = " and ".join(m["name"] for m in candidates)
    unvoiced = [n for n, w in zip(script.names, script.wanted, strict=True) if not w]
    if unvoiced and not any(presets.get(m["id"]) for m in candidates):
        return (
            f"Please choose a saved voice for {', '.join(unvoiced)} too: {models} has no voices of its own. "
            f"Saved voices: {_listed(saved_list)}."
        )
    return (
        f"{models} cannot speak {' and '.join(w for w in script.wanted if w)} together. "
        "Use saved voices for everyone, or preset voices of one model for everyone."
    )


def _candidates(speech, wanted, needs_cloning):
    """The speech models to try, best first: the one named, else the usable ones (loaded ones first)."""
    cloning = [m for m in speech if "voice-cloning" in (m.get("capabilities") or [])]
    key = (wanted or "").strip().casefold()
    if key:
        named = [m for m in speech if key in (m["id"].casefold(), m["name"].casefold())]
        if not named:
            choices = "; ".join(m["id"] for m in speech) or "none"
            raise _GatewayError(
                f'I do not know a voice model called "{wanted}". The choices are: {choices}.'
            )
        if not named[0].get("available"):
            reason = named[0].get("reason") or "it is not available"
            raise _GatewayError(f"{named[0]['name']} cannot speak right now: {reason}.")
        if needs_cloning and named[0] not in cloning:
            raise _GatewayError(
                f"{named[0]['name']} cannot use a saved voice. Leave the model empty, or pick one that can copy voices."
            )
        return named[:1]
    usable = [m for m in speech if m.get("available")]
    if not usable:
        reason = (speech[0].get("reason") if speech else "") or "none is set up"
        raise _GatewayError(f"No voice model can speak right now: {reason}.")
    if needs_cloning:
        usable = [m for m in usable if m in cloning]
        if not usable:
            raise _GatewayError(
                "A saved voice needs a voice model that can copy voices, and none is usable right now."
            )
    return sorted(usable, key=lambda m: m.get("state") not in ("ready", "loading"))


def _refusal(status, detail):
    """The sentence for an error status from the voice service."""
    if status in (401, 403):
        return "The Hearth API key was refused, so I cannot reach the voices."
    if status in (400, 409) and detail:
        return f"The voice service refused that: {detail}."
    if status == 404:
        return "The voice service no longer has that model or result. Please try again."
    if status == 422:
        return "The voice service could not use that conversation. Please try shorter turns."
    return "The voice service could not make the audio right now (it may be busy or off). Please try again in a minute."


class Tools:
    class Valves(BaseModel):
        gateway_url: str = Field(
            "http://hearth-gateway:8000", description="Hearth gateway base URL"
        )
        api_key: str = Field(
            "", description="Hearth API key (bearer token for the gateway)"
        )
        timeout_s: int = Field(10, description="Seconds to wait for a short request")
        speech_url: str = Field(
            "http://open_speakers-backend:8080",
            description="Base URL of the OpenSpeakers service (/api/tts, /api/voices)",
        )
        conversation_timeout_s: int = Field(
            900,
            description="Most seconds to wait for one conversation, submit to download",
        )
        conversation_poll_s: float = Field(
            2.0, description="Seconds between checks on a running conversation"
        )

    def __init__(self):
        self.valves = self.Valves()
        self._max_bytes = MAX_CONVERSATION_BYTES

    async def generate_conversation(
        self,
        turns: list[dict],
        voices: dict | None = None,
        model: str = "",
        __request__=None,
        __user__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ):
        """
        Make one audio file of a conversation between up to 4 speakers, each with their own voice. Saves it to the user's media library and plays it in the chat.
        :param turns: Every line in order, for example [{"speaker": "Anna", "text": "Hi Ben."}, {"speaker": "Ben", "text": "Hello!"}].
        :param voices: Optional voice for each speaker by name, for example {"Anna": "Grandma", "Ben": "Adam"}; saved (cloned) or preset voices from list_voices. A speaker left out gets a preset voice.
        :param model: Optional voice model id or name. Leave empty to choose one that has the voices.
        """
        try:
            script = _read_script(turns, voices)
            self._require_key()
            target, cast = await self._cast(script, model)
            await self._status(
                __event_emitter__,
                f"Making the conversation ({len(script.turns)} turns) with {target['name']}.",
                False,
            )
            audio, seconds = await self._make(target["id"], cast, script)
            spoken_by = ", ".join(
                f"{name}: {voice}"
                for name, (_, voice) in zip(script.names, cast, strict=True)
            )
            meta = {
                "kind": "audio",
                "model": target["id"],
                "prompt": script.transcript(),
                "voice": spoken_by,
            }
            if seconds is not None:
                meta["seconds"] = seconds
            self._link_to_message(meta, __metadata__, __chat_id__, __message_id__)
            stored = await self._store(
                __request__, __user__, audio, meta, name="conversation"
            )
        except _GatewayError as err:
            return await self._done(__event_emitter__, str(err))
        await self._show([stored], meta, __event_emitter__)
        await self._status(__event_emitter__, "The audio is ready.", True)
        return (
            f"The conversation is saved as {stored.get('name')}, playing in the chat and listed in Library > Media. "
            f"Made with {target['name']}; voices: {spoken_by}."
        )

    async def _cast(self, script, wanted_model):
        """(speech model, [(voice id, voice name)]) that can voice every speaker."""
        speech = [
            m
            for m in await self._get(
                self.valves.gateway_url, "/v1/hearth/status", "models"
            )
            if m.get("kind") == "speech"
        ]
        saved_list = await self._get(self.valves.speech_url, "/api/voices", "voices")
        saved = [_match_voice(name, saved_list) for name in script.wanted]
        candidates = _candidates(speech, wanted_model, any(saved))
        presets = {}
        for model in candidates:
            presets[model["id"]] = await self._presets(model["id"])
            cast = _assign(script.wanted, saved, presets[model["id"]])
            if cast:
                return model, cast
        for model in speech:
            if model.get("available") and model["id"] not in presets:
                presets[model["id"]] = await self._presets(model["id"])
        raise _GatewayError(
            _why_no_cast(script, saved, saved_list, candidates, presets)
        )

    async def _presets(self, model_id):
        return await self._get(
            self.valves.speech_url,
            f"/api/voices/builtin/{model_id}",
            None,
            missing_ok=True,
        )

    async def _get(self, base, path, key, missing_ok=False):
        """A list from a short GET: the whole body, or its `key`. `missing_ok` turns a 404 into an empty list."""
        down = (
            "The model controller is not answering right now. Please try again in a minute."
            if base == self.valves.gateway_url
            else VOICE_DOWN
        )
        headers = {"Authorization": f"Bearer {self.valves.api_key}"}
        timeout = aiohttp.ClientTimeout(total=self.valves.timeout_s)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(base.rstrip("/") + path, headers=headers) as resp,
            ):
                if resp.status == 404 and missing_ok:
                    return []
                if resp.status in (401, 403):
                    raise _GatewayError(_refusal(resp.status, ""))
                if resp.status != 200:
                    raise _GatewayError(down)
                body = await resp.json(content_type=None)
                return body[key] if key else list(body)
        except (TimeoutError, aiohttp.ClientError, ValueError, KeyError, TypeError):
            raise _GatewayError(down) from None

    async def _make(self, model_id, cast, script):
        """Submit the script, wait for the job (bounded) and download the mp3; returns (audio, seconds or None)."""
        payload = {
            "model_id": model_id,
            "speakers": [{"voice_id": voice_id} for voice_id, _ in cast],
            "turns": [{"speaker": i, "text": text} for i, text in script.turns],
            "output_format": "mp3",
        }
        deadline = (
            asyncio.get_running_loop().time() + self.valves.conversation_timeout_s
        )
        headers = {"Authorization": f"Bearer {self.valves.api_key}"}
        async with aiohttp.ClientSession(headers=headers) as session:
            queued = await self._call(
                session, "POST", "/api/tts/script", deadline, payload=payload
            )
            job_id = str((queued or {}).get("job_id", ""))
            if not UUID_RE.match(job_id):
                raise _GatewayError(
                    "The voice service gave an answer I did not understand. Please try again in a minute."
                )
            try:
                job = await self._wait(session, job_id, deadline)
                audio = await self._call(
                    session,
                    "GET",
                    f"/api/tts/jobs/{job_id}/audio",
                    deadline,
                    limit=self._max_bytes,
                )
            except _TooSlow:
                await self._cancel(session, job_id)
                raise
        if not audio:
            raise _GatewayError("The voice service returned no usable audio.")
        if len(audio) > self._max_bytes:
            raise _GatewayError(
                f"The audio is too large to save (the limit is {self._max_bytes // MB} MB)."
            )
        seconds = job.get("duration_seconds")
        return audio, seconds if isinstance(seconds, (int, float)) else None

    async def _wait(self, session, job_id, deadline):
        """Poll until the job finishes; returns the completed job."""
        while True:
            job = await self._call(session, "GET", f"/api/tts/jobs/{job_id}", deadline)
            status = (job or {}).get("status")
            if status in JOB_FINISHED:
                break
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise _TooSlow(TOO_SLOW)
            await asyncio.sleep(
                min(max(self.valves.conversation_poll_s, 0.01), remaining)
            )
        if status == "failed":
            reason = str(job.get("error_message") or "no reason was given")[:300]
            raise _GatewayError(f"The voice service could not finish that: {reason}.")
        if status == "cancelled":
            raise _GatewayError("That job was cancelled in the voice service.")
        return job

    async def _call(self, session, method, path, deadline, payload=None, limit=0):
        """Parsed JSON from OpenSpeakers, or up to `limit` + 1 raw bytes when `limit` is set, before `deadline`."""
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise _TooSlow(TOO_SLOW)
        url = self.valves.speech_url.rstrip("/") + path
        try:
            async with session.request(
                method,
                url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=remaining),
            ) as resp:
                if resp.status >= 400:
                    raise _GatewayError(
                        _refusal(resp.status, await self._error_detail(resp))
                    )
                if limit:
                    return await _read_bounded(resp, limit)
                return await resp.json(content_type=None)
        except TimeoutError:
            raise _TooSlow(TOO_SLOW) from None
        except (aiohttp.ClientError, ValueError):
            raise _GatewayError(VOICE_DOWN) from None

    @staticmethod
    async def _error_detail(resp):
        """The service's own one-line reason, when it sends one."""
        try:
            detail = (await resp.json(content_type=None)).get("detail")
        except (aiohttp.ClientError, ValueError, AttributeError):
            return ""
        return detail[:200].rstrip(".") if isinstance(detail, str) else ""

    async def _cancel(self, session, job_id):
        """Best effort: a job nobody waits for must not keep the GPU busy."""
        url = self.valves.speech_url.rstrip("/") + f"/api/tts/jobs/{job_id}"
        timeout = aiohttp.ClientTimeout(total=self.valves.timeout_s)
        with contextlib.suppress(TimeoutError, aiohttp.ClientError):
            async with session.delete(url, timeout=timeout):
                pass

    def _require_key(self):
        if not self.valves.api_key:
            raise _GatewayError(
                "The Hearth API key is not set in this tool's settings (Valves), so I cannot reach the voices."
            )

    async def _done(self, emitter, text):
        await self._status(emitter, text, True)
        return text

    # copy
    async def _status(self, emitter, text, done):
        if emitter:
            await emitter(
                {"type": "status", "data": {"description": text, "done": done}}
            )

    # copy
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

    # copy
    async def _store(self, request, user, audio, meta, **kind):
        try:
            return await self._store_audio(request, user, audio, meta, **kind)
        except (OSError, ValueError, HTTPException):
            raise _GatewayError(
                "I made the audio but could not save it. Please try again in a minute."
            ) from None

    # copy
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
