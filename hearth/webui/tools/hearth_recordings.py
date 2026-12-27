"""
title: Hearth Recordings
description: Clean, separate and transcribe a recording attached to the chat, and say who spoke when (OpenAudio).
version: 0.1.0
"""

import asyncio
import json
import re
from pathlib import Path
from uuid import UUID

import aiohttp
from fastapi import HTTPException
from pydantic import BaseModel, Field

MB = 1024 * 1024
MAX_AUDIO_BYTES = 25 * MB
AUDIO_DOWN = (
    "The audio service is not answering right now. Please try again in a minute."
)
AUDIO_TOO_SLOW = (
    "That is taking longer than I can wait here, so I stopped waiting. "
    "The audio service may still finish it; please try again later."
)
JOB_FINISHED = ("succeeded", "failed", "cancelled")
REPORT_FORMATS = ("txt", "srt", "vtt", "json", "csv", "tsv", "rttm")
MAX_REPORT_BYTES = MB
MAX_REPORT_CHARS = 6000
MAX_RESULT_FILES = 4
# GET /api/v1/recordings/{id}/transcript: 200 segments a page is the service's own maximum.
TRANSCRIPT_PAGE_SIZE = 200
MAX_TRANSCRIPT_PAGES = 10
MAX_TRANSCRIPT_PAGE_BYTES = 4 * MB
CUT_NOTE = "[cut: the rest is longer than I can show here]"
# A transcribe job's summary ends in the first 200 characters of the words; the full transcript replaces them.
SUMMARY_PREVIEW_RE = re.compile(r"(\bwords with \S+?):\s.*\Z", re.DOTALL)
NOT_UNDERSTOOD = "The audio service gave an answer I did not understand. Please try again in a minute."
UUID_RE = re.compile(r"^[0-9a-fA-F-]{32,40}$")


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


def _read_page(raw):
    """([(whole seconds, speaker id, text)], next cursor or None) from one page of a transcript."""
    try:
        body = json.loads(raw)
        segments = []
        for item in body["items"]:
            note = item["annotation"]
            text = " ".join(str(note.get("label") or "").split())
            start = max(0, int(float(note["start_s"])))
            if text:
                segments.append((start, str(note.get("speaker_id") or ""), text))
        cursor = body.get("next_cursor")
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise _GatewayError(NOT_UNDERSTOOD) from None
    return segments, cursor if isinstance(cursor, str) else None


def _transcript_text(segments, more):
    """One "[m:ss] Speaker N: text" line per segment, speakers numbered as they appear, cut at the report limit."""
    numbers, lines = {}, []
    for seconds, speaker, text in segments:
        who = "Unknown speaker"
        if speaker:
            who = f"Speaker {numbers.setdefault(speaker, len(numbers) + 1)}"
        lines.append(f"[{seconds // 60}:{seconds % 60:02d}] {who}: {text}")
    body = "\n".join(lines)
    if len(body) > MAX_REPORT_CHARS:
        end = body.rfind("\n", 0, MAX_REPORT_CHARS + 1)
        body = body[: end if end > 0 else MAX_REPORT_CHARS]
        more = True
    return f"{body}\n{CUT_NOTE}" if more else body


class _AudioAsk:
    """What one OpenAudio tool call wants: the operation, its params, the recording and how to word the answer."""

    def __init__(self, operation, params, file, what, suffix):
        self.operation = operation
        self.params = params
        self.file = file
        self.what = (
            what  # label for the result (what to pull out); falls back to the file name
        )
        self.suffix = suffix  # appended to the saved file's name
        self.source = ""
        self.say = ""  # sentence template for audio results with {names}; empty means a text answer


class Tools:
    class Valves(BaseModel):
        audio_url: str = Field(
            "http://openaudio-api:8080",
            description="Base URL of the OpenAudio service (/v1/jobs, /v1/outputs); no token, container network only",
        )
        audio_timeout_s: int = Field(
            600, description="Most seconds to wait for one audio job, upload to result"
        )
        audio_poll_s: float = Field(
            2.0, description="Seconds between checks on a running audio job"
        )
        audio_max_mb: int = Field(
            200, description="Largest recording (and result) handled in memory, in MB"
        )

    def __init__(self):
        self.valves = self.Valves()

    async def clean_audio(
        self,
        file: str = "",
        __files__=None,
        __user__=None,
        __request__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ):
        """
        Remove background noise from a recording the user attached to the chat. Saves the cleaned audio as a file in the user's media library and plays it in the chat. Takes about a minute for a few minutes of audio.
        :param file: The name of the attached recording. Leave empty when only one file is attached.
        """
        ask = _AudioAsk("clean", {}, file, None, "clean")
        ask.say = "The cleaned recording is saved as {names} and playing in the chat."
        return await self._audio_task(
            ask,
            __files__,
            __user__,
            __request__,
            __metadata__,
            __chat_id__,
            __message_id__,
            __event_emitter__,
        )

    async def separate_sound(
        self,
        what: str,
        file: str = "",
        __files__=None,
        __user__=None,
        __request__=None,
        __metadata__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ):
        """
        Pull one sound out of a recording the user attached (for example a car horn, a dog barking or a man speaking). Saves the isolated sound and the rest of the recording as audio files and plays them in the chat.
        :param what: A few words describing the sound to pull out.
        :param file: The name of the attached recording. Leave empty when only one file is attached.
        """
        what = (what or "").strip()
        if not what:
            return await self._done(
                __event_emitter__,
                "Please describe the sound to pull out, for example a car horn.",
            )
        ask = _AudioAsk("separate", {"prompt": what[:200]}, file, what, "separate")
        ask.say = (
            f'The "{what[:80]}" sound and the rest of the recording are saved as '
            "{names} and playing in the chat."
        )
        return await self._audio_task(
            ask,
            __files__,
            __user__,
            __request__,
            __metadata__,
            __chat_id__,
            __message_id__,
            __event_emitter__,
        )

    async def who_spoke_when(
        self, file: str = "", __files__=None, __user__=None, __event_emitter__=None
    ) -> str:
        """
        Find out how many people speak in a recording the user attached and when each one speaks.
        :param file: The name of the attached recording. Leave empty when only one file is attached.
        """
        ask = _AudioAsk("diarize", {}, file, None, "")
        return await self._audio_task(
            ask, __files__, __user__, None, None, None, None, __event_emitter__
        )

    async def transcribe_audio(
        self,
        file: str = "",
        language: str = "",
        __files__=None,
        __user__=None,
        __event_emitter__=None,
    ) -> str:
        """
        Write down the words spoken in a recording the user attached, with who said them.
        :param file: The name of the attached recording. Leave empty when only one file is attached.
        :param language: Optional two letter language code such as en or de. Leave empty to detect it.
        """
        params = {"language": language.strip()} if (language or "").strip() else {}
        ask = _AudioAsk("transcribe", params, file, None, "")
        return await self._audio_task(
            ask, __files__, __user__, None, None, None, None, __event_emitter__
        )

    async def _audio_task(
        self, ask, files, user, request, metadata, chat_id, message_id, emitter
    ):
        """One OpenAudio job from the attached recording to the answer: audio files saved and played, or text."""
        try:
            chat_file = await self._pick_audio_file(
                ask.file, files, user, self.valves.audio_max_mb * MB
            )
            ask.source = chat_file[0]
            await self._status(
                emitter, f"Sending {ask.source} to the audio service.", False
            )
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.valves.audio_timeout_s
            async with aiohttp.ClientSession() as session:
                job = await self._audio_job(session, deadline, ask, chat_file, emitter)
                if ask.say:
                    meta = {
                        "kind": "audio",
                        "model": "openaudio",
                        "operation": ask.operation,
                        "prompt": f"{ask.operation}: {ask.what or ask.source}",
                    }
                    self._link_to_message(meta, metadata, chat_id, message_id)
                    stored = await self._audio_results(
                        session, deadline, job, ask, (request, user, meta)
                    )
                else:
                    text = await self._audio_report(
                        session, deadline, job, ask.operation
                    )
        except _GatewayError as err:
            return await self._done(emitter, str(err))
        if not ask.say:
            await self._status(emitter, "The answer is ready.", True)
            return text
        await self._show(stored, meta, emitter)
        await self._status(emitter, "The audio is ready.", True)
        names = ", ".join(str(f.get("name")) for f in stored)
        return ask.say.format(names=names)

    async def _audio_job(self, session, deadline, ask, chat_file, emitter):
        """Submit the recording and poll (bounded by `deadline`) until the job finishes; returns the finished job."""
        filename, content_type, data = chat_file
        form = aiohttp.FormData()
        form.add_field("operation", ask.operation)
        form.add_field("params", json.dumps(ask.params))
        form.add_field("file", data, filename=filename, content_type=content_type)
        _, job = await self._audio_fetch(
            session, "POST", "/v1/jobs", deadline, data=form
        )
        job_id = str((job or {}).get("job_id", ""))
        if not UUID_RE.match(job_id):
            raise _GatewayError(NOT_UNDERSTOOD)
        while job.get("status") not in JOB_FINISHED:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise _GatewayError(AUDIO_TOO_SLOW)
            await asyncio.sleep(min(max(self.valves.audio_poll_s, 0.01), remaining))
            _, job = await self._audio_fetch(
                session, "GET", f"/v1/jobs/{job_id}", deadline
            )
            if isinstance(job.get("progress"), (int, float)) and job["progress"] > 0:
                await self._status(
                    emitter,
                    f"Working on {ask.source}: {round(job['progress'] * 100)}%.",
                    False,
                )
        if job["status"] == "failed":
            reason = str(job.get("error") or "no reason was given")[:300]
            raise _GatewayError(f"The audio service could not finish that: {reason}.")
        if job["status"] == "cancelled":
            raise _GatewayError("That job was cancelled in the audio service.")
        return job

    async def _audio_results(self, session, deadline, job, ask, saving):
        """Download the audio results of a finished job and save each as a file; returns the saved file dicts."""
        request, user, meta = saving
        outputs = [o for o in job.get("outputs") or [] if o.get("kind") == "audio"][
            :MAX_RESULT_FILES
        ]
        if not outputs:
            raise _GatewayError(
                f"The audio service finished but made no audio. {job.get('summary') or ''}".strip()
            )
        stem = (
            re.sub(r"[^A-Za-z0-9._-]+", "-", Path(ask.source).stem)[:60] or "recording"
        )
        saved = []
        for out in outputs:
            audio = await self._audio_download(
                session, deadline, out, self.valves.audio_max_mb * MB
            )
            media = str(out.get("media_type") or "")
            saved.append(
                await self._store(
                    request,
                    user,
                    audio,
                    dict(meta),
                    content_type=media if media.startswith("audio/") else "audio/wav",
                    name=f"{stem}-{ask.suffix}"
                    if len(outputs) == 1
                    else f"{stem}-{ask.suffix}-{len(saved) + 1}",
                )
            )
        return saved

    async def _audio_report(self, session, deadline, job, operation):
        """What a finished analysis job found: its summary with the full transcript, else with its first text report."""
        summary = str(job.get("summary") or "").strip()
        recording = job.get("recording")
        if recording and operation == "transcribe":
            summary = SUMMARY_PREVIEW_RE.sub(r"\1.", summary)
            segments, more = await self._transcript(session, deadline, recording)
            if segments:
                return f"{summary}\n\n{_transcript_text(segments, more)}".strip()
        if recording and operation == "diarize":
            try:
                segments, more = await self._transcript(session, deadline, recording)
            except _GatewayError:
                segments, more = [], False  # the report below still says who spoke when
            if any(speaker for _, speaker, _ in segments):
                return f"{summary}\n\n{_transcript_text(segments, more)}".strip()
        parts = [summary]
        report = next(
            (
                o
                for o in job.get("outputs") or []
                if o.get("kind") != "audio"
                and str(o.get("format", "")).lower() in REPORT_FORMATS
            ),
            None,
        )
        if report:
            raw = await self._audio_download(
                session, deadline, report, MAX_REPORT_BYTES, cut=True
            )
            body = raw.decode("utf-8", errors="replace")
            if len(body) > MAX_REPORT_CHARS:
                body = f"{body[:MAX_REPORT_CHARS]}\n{CUT_NOTE}"
            parts.append(body.strip())
        return (
            "\n\n".join(p for p in parts if p)
            or "The audio service finished but had nothing to report."
        )

    async def _transcript(self, session, deadline, recording):
        """(segments, True when more were left unread) of a recording, reading only as far as can be shown."""
        try:
            recording_id = UUID(str(recording["id"]))
        except (KeyError, TypeError, ValueError):
            raise _GatewayError(NOT_UNDERSTOOD) from None
        segments, cursor, length = [], None, 0
        for _ in range(MAX_TRANSCRIPT_PAGES):
            query = {"limit": str(TRANSCRIPT_PAGE_SIZE)}
            if cursor:
                query["cursor"] = cursor
            _, raw = await self._audio_fetch(
                session,
                "GET",
                f"/api/v1/recordings/{recording_id}/transcript",
                deadline,
                params=query,
                limit=MAX_TRANSCRIPT_PAGE_BYTES,
                missing="The transcript is no longer in the audio service. Please run it again.",
            )
            if len(raw) > MAX_TRANSCRIPT_PAGE_BYTES:
                raise _GatewayError("The transcript is too large to handle here.")
            page, cursor = _read_page(raw)
            segments += page
            length += sum(len(text) for _, _, text in page)
            if not cursor or length > MAX_REPORT_CHARS:
                break
        return segments, bool(cursor)

    async def _audio_download(self, session, deadline, output, limit, cut=False):
        out_id = str(output.get("id", ""))
        if not UUID_RE.match(out_id):
            raise _GatewayError(NOT_UNDERSTOOD)
        _, body = await self._audio_fetch(
            session,
            "GET",
            f"/v1/outputs/{out_id}",
            deadline,
            limit=limit,
            missing="The result file is no longer in the audio service. Please run it again.",
        )
        if len(body) > limit and not cut:
            raise _GatewayError(
                f"The result is too large to handle here (the limit is {limit // MB} MB)."
            )
        return body[:limit]

    async def _audio_fetch(
        self,
        session,
        method,
        path,
        deadline,
        data=None,
        limit=0,
        missing="",
        params=None,
    ):
        """(status, body) from OpenAudio: parsed JSON, or raw bytes up to `limit` + 1 when `limit` is set. Trouble becomes a sentence."""
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise _GatewayError(AUDIO_TOO_SLOW)
        url = self.valves.audio_url.rstrip("/") + path
        try:
            async with session.request(
                method,
                url,
                data=data,
                params=params,
                timeout=aiohttp.ClientTimeout(total=remaining),
            ) as resp:
                if resp.status >= 400:
                    raise self._audio_error(
                        resp.status, await self._error_detail(resp), missing
                    )
                if limit:
                    return resp.status, await _read_bounded(resp, limit)
                return resp.status, await resp.json(content_type=None)
        except TimeoutError:
            raise _GatewayError(AUDIO_TOO_SLOW) from None
        except (aiohttp.ClientError, ValueError):
            raise _GatewayError(AUDIO_DOWN) from None

    @staticmethod
    async def _error_detail(resp):
        try:
            body = await resp.json(content_type=None)
            return str(body.get("detail", ""))[:120]
        except (aiohttp.ClientError, ValueError, AttributeError):
            return ""

    @staticmethod
    def _audio_error(status, detail, missing=""):
        if status == 404 and missing:
            return _GatewayError(missing)
        if status == 413:
            return _GatewayError(
                "That recording is too large for the audio service (it takes up to 2 GB and 4 hours of audio)."
            )
        if status in (400, 422):
            more = f" ({detail})" if detail else ""
            return _GatewayError(
                f"The audio service could not read that file{more}. Please try a WAV, MP3, FLAC, M4A or OGG recording."
            )
        if status == 503:
            return _GatewayError(
                "The audio service is not ready yet (its models may still be loading). Please try again in a minute."
            )
        return _GatewayError(
            "The audio service could not do that right now. Please try again in a minute."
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

    # copy
    async def _show(self, stored, meta, emitter):
        """Put saved audio files on the chat message, where the page plays them with the person's own sign-in."""
        files = [{"type": "audio", **file} for file in stored]
        # A page showing a saved chat replaces the message's files with what it is sent, so send all of them.
        every = await self._add_to_message(meta, files)
        if emitter:
            await emitter(
                {"type": "chat:message:files", "data": {"files": every or files}}
            )

    # copy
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

    # copy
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

    # copy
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
