"""
title: Hearth Music and Sounds
description: Make music and sound effects on the home server (OpenSoundRoom), play them in the chat and keep them in the library.
version: 0.1.0
"""

import asyncio
import hashlib
import json
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import aiohttp
from fastapi import HTTPException
from pydantic import BaseModel, Field

MB = 1024 * 1024
APP = "opensoundroom"
OPERATIONS = {"music": ("music", "music"), "sound_effect": ("sound effect", "effect")}
FINISHED = ("succeeded", "failed", "cancelled")
FFMPEG_TIMEOUT_S = 120
TRUE_PEAK_DB = -1.5
MANIFEST = "opensuite.media-output/1"
SOUND_DOWN = "The music and sound service is not answering right now. Please try again in a minute."
NOT_UNDERSTOOD = "The music and sound service gave an answer I did not understand."


# Open WebUI loads a tool from one source text, so the helpers marked "copy" below are copies of
# hearth_switchboard.py; a test keeps them identical.
# copy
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


# copy
class _GatewayError(Exception):
    """A problem to tell the user, in a sentence."""


async def _loudnorm(source, audio_filter, *output):
    """One pass of FFmpeg's loudnorm filter (EBU R128): the values it reports, or None when it cannot run."""
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-y"]
    command += ["-format_whitelist", "flac,wav", "-i", str(source), "-map", "0:a:0"]
    command += ["-af", f"{audio_filter}:print_format=json", *output]
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        return None
    try:
        async with asyncio.timeout(FFMPEG_TIMEOUT_S):
            _, messages = await process.communicate()
    except TimeoutError:
        return None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0:
        return None
    text = messages.decode(errors="replace")
    try:
        # The last thing the filter writes is one flat JSON object.
        return json.loads(text[text.rindex("{") : text.rindex("}") + 1])
    except ValueError:
        return None


async def _louder(audio, suffix, rate, target):
    """(a louder copy in the same format, its loudness, its true peak) from two loudnorm passes, else None."""
    with tempfile.TemporaryDirectory() as folder:
        source, made = Path(folder) / f"in.{suffix}", Path(folder) / f"out.{suffix}"
        await asyncio.to_thread(source.write_bytes, audio)
        wanted = f"loudnorm=I={target}:TP={TRUE_PEAK_DB}:LRA=11"
        first = await _loudnorm(source, wanted, "-f", "null", "-")
        if first is None:
            return None
        try:
            measured = (
                f"{wanted}:measured_I={float(first['input_i'])}:measured_TP={float(first['input_tp'])}"
                f":measured_LRA={float(first['input_lra'])}:measured_thresh={float(first['input_thresh'])}"
                f":offset={float(first['target_offset'])}:linear=true"
            )
        except (KeyError, ValueError):
            return None
        codec = "flac" if suffix == "flac" else "pcm_s16le"
        second = await _loudnorm(
            source, measured, "-ar", str(rate), "-c:a", codec, str(made)
        )
        if second is None:
            return None
        try:
            levels = float(second["output_i"]), float(second["output_tp"])
        except (KeyError, ValueError):
            return None
        return (await asyncio.to_thread(made.read_bytes), *levels)


def _checksum(data):
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _length_text(limits):
    return (
        f"{limits.get('min_seconds', 0):g} to {limits.get('max_seconds', 0):g} seconds"
    )


def _check_limits(model, params):
    """A sentence when the chosen model cannot take a value, from the limits the service reports."""
    limits, name = model.get("limits") or {}, model.get("name") or model.get("id")
    seconds, count = params["seconds"], params["count"]
    if (
        not limits.get("min_seconds", 0)
        <= seconds
        <= limits.get("max_seconds", seconds)
    ):
        raise _GatewayError(
            f"{name} makes {_length_text(limits)}; {seconds:g} is outside that."
        )
    if not 1 <= count <= limits.get("max_count", count):
        raise _GatewayError(
            f"{name} makes at most {limits.get('max_count')} versions at once."
        )
    accepts = limits.get("accepts") or []
    for field, word in (
        ("bpm", "a tempo"),
        ("key", "a musical key"),
        ("lyrics", "lyrics"),
        ("seed", "a seed"),
    ):
        if field in params and field not in accepts:
            raise _GatewayError(f"{name} does not take {word}.")
    tempo = limits.get("bpm")
    if "bpm" in params and tempo and not tempo["min"] <= params["bpm"] <= tempo["max"]:
        raise _GatewayError(
            f"{name} takes a tempo from {tempo['min']} to {tempo['max']}."
        )


class Tools:
    class Valves(BaseModel):
        gateway_url: str = Field(
            "http://hearth-gateway:8000",
            description="Base URL of the Hearth gateway on the Docker network",
        )
        api_key: str = Field(
            "",
            description="HEARTH_API_KEY",
            json_schema_extra={"input": {"type": "password"}},
        )
        web_url: str = Field(
            "", description="Address people open OpenSoundRoom at, for job links"
        )
        music_model: str = Field(
            "", description="Default music model; empty: the service's"
        )
        effect_model: str = Field(
            "", description="Default sound effect model; empty: the service's"
        )
        inline_wait_s: int = Field(
            45,
            description="Seconds to wait in the chat before handing back the job link",
        )
        poll_s: float = Field(2.0, description="Seconds between checks on a job")
        timeout_s: int = Field(60, description="Timeout for one request to the gateway")
        max_mb: int = Field(200, description="Largest sound file handled, in MB")
        louder_lufs: float = Field(
            -16.0,
            description="A sound more than 2 LU quieter than this gets a louder copy (LUFS); 0: never",
        )

    def __init__(self):
        self.valves = self.Valves()

    async def make_music(
        self,
        prompt: str,
        seconds: float = 30,
        bpm: int = 0,
        key: str = "",
        instrumental: bool = True,
        lyrics: str = "",
        count: int = 1,
        seed: int = -1,
        format: str = "flac",
        model: str = "",
        queue: bool = False,
        __user__=None,
        __request__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ) -> str:
        """
        Make music from a description: a tune, a song or background music. Call this when the user asks for music.
        :param prompt: The mood, style and instruments, in English.
        :param seconds: Length in seconds.
        :param bpm: Tempo in beats per minute; 0 leaves it to the model.
        :param key: Musical key such as "F# minor"; empty leaves it to the model.
        :param instrumental: False only when the user wants singing.
        :param lyrics: The words to sing, only words the user wrote or asked for.
        :param count: How many versions to make (1 to 4).
        :param seed: A number that repeats a result; -1 for a new one.
        :param format: "flac" or "wav".
        :param model: A model id or name; empty for the default.
        :param queue: True to only queue the job and give its link, without waiting.
        """
        params = {
            "prompt": prompt,
            "seconds": seconds,
            "count": count,
            "format": format,
        }
        if bpm:
            params["bpm"] = bpm
        if key.strip():
            params["key"] = key.strip()
        if lyrics.strip():
            params["lyrics"], instrumental = lyrics.strip(), False
        if seed >= 0:
            params["seed"] = seed
        params["instrumental"] = instrumental
        return await self._make(
            "music",
            params,
            model or self.valves.music_model,
            queue,
            (__user__, __request__, __metadata__, __chat_id__, __message_id__),
            __event_emitter__,
        )

    async def make_sound_effect(
        self,
        prompt: str,
        seconds: float = 5,
        count: int = 1,
        seed: int = -1,
        format: str = "flac",
        model: str = "",
        queue: bool = False,
        __user__=None,
        __request__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ) -> str:
        """
        Make a sound effect or ambience from a description, such as a door creaking or rain on a tent.
        :param prompt: What is heard, in English.
        :param seconds: Length in seconds.
        :param count: How many versions to make (1 to 4).
        :param seed: A number that repeats a result; -1 for a new one.
        :param format: "flac" or "wav".
        :param model: A model id or name; empty for the default.
        :param queue: True to only queue the job and give its link, without waiting.
        """
        params = {
            "prompt": prompt,
            "seconds": seconds,
            "count": count,
            "format": format,
        }
        if seed >= 0:
            params["seed"] = seed
        return await self._make(
            "sound_effect",
            params,
            model or self.valves.effect_model,
            queue,
            (__user__, __request__, __metadata__, __chat_id__, __message_id__),
            __event_emitter__,
        )

    async def media_job(
        self,
        job_id: str,
        app: str = APP,
        __user__=None,
        __request__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ) -> str:
        """
        Look at a queued music or sound job ("is it ready?") and, when it is finished, save it and play it here.
        :param job_id: The job id given when the job was queued.
        :param app: The app that has the job: "opensoundroom".
        """
        where = (__user__, __request__, __metadata__, __chat_id__, __message_id__)
        if app.strip().lower() != APP:
            return f"I can only look at jobs in {APP}."
        try:
            job_id = str(UUID(job_id.strip()))
        except ValueError:
            return "That is not a job id; it looks like 01234567-89ab-cdef-0123-456789abcdef."
        try:
            async with self._session() as session:
                job = await self._call(session, "GET", f"/jobs/{job_id}")
                if job.get("status") not in FINISHED:
                    return await self._done(
                        __event_emitter__, self._waiting(job, job_id)
                    )
                return await self._finish(session, job, where, __event_emitter__)
        except _GatewayError as err:
            return await self._done(__event_emitter__, str(err))

    async def _make(self, operation, params, wanted, queue, where, emitter):
        """Check, submit, wait a while, then play the result or hand back the job's link."""
        try:
            if not params["prompt"].strip():
                raise _GatewayError("Please describe what should be heard.")
            async with self._session() as session:
                model = await self._model(session, operation, wanted)
                params["model"] = model["id"]
                _check_limits(model, params)
                accepted = await self._call(
                    session,
                    "POST",
                    "/jobs",
                    json={"operation": operation, "params": params},
                    headers={"Idempotency-Key": str(uuid4())},
                )
                job_id = str(accepted.get("job_id", ""))
                if not job_id:
                    raise _GatewayError(NOT_UNDERSTOOD)
                noun = OPERATIONS[operation][0]
                await self._status(
                    emitter,
                    f"Making {noun} with {model.get('name', model['id'])}. {self._link(job_id)}".strip(),
                    False,
                )
                if queue:
                    return await self._done(
                        emitter,
                        f"Queued in OpenSoundRoom as job {job_id}. {self._link(job_id)} "
                        "Ask later whether it is ready (media_job).",
                    )
                job = await self._wait(session, job_id, emitter)
                if job.get("status") not in FINISHED:
                    return await self._done(emitter, self._waiting(job, job_id))
                return await self._finish(session, job, where, emitter)
        except _GatewayError as err:
            return await self._done(emitter, str(err))

    async def _model(self, session, operation, wanted):
        """The model to use, from what the service says it offers now."""
        listed = await self._call(session, "GET", "/operations")
        entry = next(
            (o for o in listed.get("operations", []) if o.get("id") == operation), None
        )
        noun = OPERATIONS[operation][0]
        if entry is None or not entry.get("ready"):
            reason = (entry or {}).get("reason") or "the service does not offer it"
            raise _GatewayError(f"I cannot make {noun} right now: {reason}.")
        models = entry.get("models") or []
        key = wanted.strip().casefold()
        for model in models:
            names = (str(model.get("id", "")), str(model.get("name", "")))
            if (key and key in (n.casefold() for n in names)) or (
                not key and model.get("default")
            ):
                if not model.get("ready"):
                    raise _GatewayError(
                        f"{names[1]} is not ready: {model.get('reason')}."
                    )
                return model
        known = ", ".join(str(m.get("id")) for m in models) or "none"
        raise _GatewayError(
            f'There is no {noun} model "{wanted}". The choices are: {known}.'
        )

    async def _wait(self, session, job_id, emitter):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.valves.inline_wait_s
        said = ""
        while True:
            job = await self._call(session, "GET", f"/jobs/{job_id}")
            summary = str(job.get("summary") or "")
            if job.get("status") in FINISHED or loop.time() >= deadline:
                return job
            if summary and summary != said:
                said = summary
                await self._status(
                    emitter, f"{summary}. {self._link(job_id)}".strip(), False
                )
            await asyncio.sleep(max(self.valves.poll_s, 0.01))

    async def _finish(self, session, job, where, emitter):
        """The answer for a finished job: its files saved and played, or why there are none."""
        job_id, operation = str(job.get("job_id")), job.get("operation")
        if job.get("status") != "succeeded":
            reason = str(job.get("error") or f"it was {job.get('status')}")[:300]
            raise _GatewayError(
                f"The job did not finish: {reason.rstrip('.')}. {self._link(job_id)}".strip()
            )
        outputs = [o for o in job.get("outputs") or [] if isinstance(o, dict)]
        if not outputs or operation not in OPERATIONS:
            raise _GatewayError("The job finished but made no sound.")
        saved, notes = [], []
        for number, out in enumerate(outputs, start=1):
            suffix = f"-{number}" if len(outputs) > 1 else ""
            file, note = await self._save(
                session, job_id, operation, out, suffix, where
            )
            saved.append(file)
            notes.append(note)
        if emitter:
            await emitter(
                {
                    "type": "files",
                    "data": {
                        "files": [
                            {
                                "type": "audio",
                                **{
                                    k: f.get(k)
                                    for k in ("id", "url", "name", "content_type")
                                },
                            }
                            for f in saved
                        ]
                    },
                }
            )
        await self._status(emitter, "The sound is ready.", True)
        lines = "\n\n".join(
            f"<audio controls>{f['url']}</audio>\n\n[Download {f['name']}]({f['url']}?attachment=true)"
            for f in saved
        )
        return (
            f"Done and saved to the library. {' '.join(notes)} {self._link(job_id)}\n"
            "End your reply with these lines exactly as written, each on its own line, so the sound can be played:\n\n"
            f"{lines}"
        )

    async def _save(self, session, job_id, operation, out, suffix, where):
        """One output as a file of the user's, with the record of where it came from."""
        user, request, metadata, chat_id, message_id = where
        origin = dict(out.get("origin") or {})
        measured = dict(out.get("measured") or {})
        media = str(out.get("media_type") or "audio/flac")
        kind_suffix = "wav" if media.endswith("wav") else "flac"
        audio = await self._download(session, str(out.get("id", "")))
        loudness, note = measured.get("loudness_lufs"), ""
        target = self.valves.louder_lufs
        if target and loudness is not None and loudness < target - 2:
            made = await _louder(
                audio, kind_suffix, measured.get("sample_rate") or 48000, target
            )
            if made:
                origin["derived_from"] = [_checksum(audio)]
                audio, measured["loudness_lufs"], measured["peak_dbtp"] = made
                note = (
                    f"It was quiet ({loudness:g} LUFS), so this copy was made louder "
                    f"({measured['loudness_lufs']:g} LUFS); the original is in OpenSoundRoom."
                )
        words = re.sub(r"[^a-z0-9]+", "-", str(origin.get("prompt", "")).lower())
        name = f"generated-{OPERATIONS[operation][1]}-{words.strip('-')[:40].strip('-') or 'sound'}{suffix}"
        record = {
            "schema": MANIFEST,
            "asset": _checksum(audio),
            "kind": operation,
            "media_type": media,
            "bytes": len(audio),
            "name": f"{name}.{kind_suffix}",
            "origin": {
                **origin,
                "app": APP,
                "job": job_id,
                "output": out.get("id"),
                "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            "measured": {**measured, "width": None, "height": None, "fps": None},
            "links": {
                "ui": f"/history?job={job_id}",
                "content": f"/v1/outputs/{out.get('id')}",
            },
        }
        meta = {
            "kind": "audio",
            "model": origin.get("model"),
            "prompt": origin.get("prompt"),
            "seconds": measured.get("seconds"),
            "media_output": record,
        }
        self._link_to_message(meta, metadata, chat_id, message_id)
        try:
            file = await self._store(
                request, user, audio, meta, content_type=media, name=name
            )
        except _GatewayError as err:
            raise _GatewayError(
                f"{err} The job is kept: {self._link(job_id) or job_id}"
            ) from None
        return file, note

    def _waiting(self, job, job_id):
        summary = str(job.get("summary") or job.get("status") or "queued").rstrip(".")
        return (
            f"Not finished yet ({summary}). It keeps running in OpenSoundRoom as job {job_id}. "
            f"{self._link(job_id)} Ask later whether it is ready (media_job)."
        )

    def _link(self, job_id):
        base = self.valves.web_url.rstrip("/")
        return f"{base}/history?job={job_id}" if base else ""

    def _session(self):
        if not self.valves.api_key:
            raise _GatewayError(
                "The Hearth API key is not set in this tool's settings (Valves), so I cannot make sounds."
            )
        return aiohttp.ClientSession(
            headers={"Authorization": f"Bearer {self.valves.api_key}"},
            timeout=aiohttp.ClientTimeout(total=self.valves.timeout_s),
        )

    async def _call(self, session, method, path, **kwargs):
        """The JSON of one /v1/sound call; a refusal or trouble becomes a sentence."""
        url = f"{self.valves.gateway_url.rstrip('/')}/v1/sound{path}"
        try:
            async with session.request(method, url, **kwargs) as resp:
                raw = await _read_bounded(resp, 4 * MB)
                body = json.loads(raw)
                if resp.status < 400 and isinstance(body, dict):
                    return body
                raise self._refusal(resp.status, body)
        except (TimeoutError, aiohttp.ClientError):
            raise _GatewayError(SOUND_DOWN) from None
        except ValueError:
            raise _GatewayError(NOT_UNDERSTOOD) from None

    @staticmethod
    def _refusal(status, body):
        body = body if isinstance(body, dict) else {}
        if status == 401:
            return _GatewayError(
                "The Hearth API key was refused, so I cannot make sounds."
            )
        message = str(
            body.get("message") or body.get("detail") or "no reason was given"
        )[:300]
        field = f"{body['field']}: " if body.get("field") else ""
        return _GatewayError(
            f"The sound service refused that. {field}{message.rstrip('.')}."
        )

    async def _download(self, session, output_id):
        limit = self.valves.max_mb * MB
        try:
            url = f"{self.valves.gateway_url.rstrip('/')}/v1/sound/outputs/{UUID(output_id)}"
            async with session.get(url) as resp:
                if resp.status != 200:
                    raise _GatewayError(
                        "The result file could not be fetched from the sound service."
                    )
                data = await _read_bounded(resp, limit)
        except ValueError:
            raise _GatewayError(NOT_UNDERSTOOD) from None
        except (TimeoutError, aiohttp.ClientError):
            raise _GatewayError(SOUND_DOWN) from None
        if len(data) > limit:
            raise _GatewayError(
                f"The sound is too large to keep here (the limit is {self.valves.max_mb} MB)."
            )
        return data

    # copy
    @staticmethod
    def _link_to_message(meta, metadata, chat_id, message_id):
        """Tie a saved file to its chat message when both ids are known (temporary and channel chats have none)."""
        ids = metadata or {}
        chat_id = chat_id or ids.get("chat_id")
        message_id = message_id or ids.get("message_id")
        if chat_id and message_id:
            meta.update({"chat_id": chat_id, "message_id": message_id})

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

    # copy
    async def _status(self, emitter, text, done):
        if emitter:
            await emitter(
                {"type": "status", "data": {"description": text, "done": done}}
            )

    # copy
    async def _done(self, emitter, text):
        await self._status(emitter, text, True)
        return text
