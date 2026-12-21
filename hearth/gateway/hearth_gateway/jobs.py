"""Video job service: bounded queue per model, one worker per model, one open sync request per running job."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .settings import Settings
from .upstream import Upstream, UpstreamError

SIZE_RE = re.compile(r"^(\d+)x(\d+)$")
POLL_S = 2.0


class QueueFull(Exception):
    """The model already has a full queue; the caller answers 429."""


class UnknownModel(KeyError):
    """No video model with this id."""


def video_params(
    spec: dict[str, Any], seconds: float | None, size: str | None
) -> dict[str, int]:
    """Seconds and WxH -> num_frames (8k+1 at the model fps), width and height (multiples of size_multiple)."""
    fps, multiple = spec["fps"], spec["size_multiple"]
    wanted = spec["default_seconds"] if seconds is None else seconds
    wanted = min(max(wanted, 1 / fps), spec["max_seconds"])
    frames = max(1, round(wanted * fps / 8)) * 8 + 1
    match = SIZE_RE.match(size or "") or SIZE_RE.match(spec["default_size"])
    width, height = (
        max(multiple, int(g) // multiple * multiple) for g in match.groups()
    )
    return {"num_frames": frames, "width": width, "height": height, "fps": fps}


@dataclass
class Job:
    record: dict[str, Any]
    prompt: str
    params: dict[str, int]
    reference: tuple[str, bytes, str] | None


class JobService:
    def __init__(
        self,
        settings: Settings,
        registry: dict[str, Any],
        availability: dict[str, dict[str, Any]],
        upstream: Upstream,
    ):
        self._s = settings
        self._reg = registry
        self._avail = availability
        self._up = upstream
        self._video = {
            m: spec["video"]
            for m, spec in registry["models"].items()
            if spec["kind"] == "video"
        }
        self._records: dict[str, dict[str, Any]] = {}
        self._files: dict[str, float] = {}
        self._queues: dict[str, asyncio.Queue[Job]] = {}
        self._workers: list[asyncio.Task[None]] = []
        self._running: set[str] = set()

    async def start(self) -> None:
        self._s.videos_dir.mkdir(parents=True, exist_ok=True)
        for old in self._s.videos_dir.glob("*.mp4"):
            old.unlink()
        for model_id in self._video:
            self._queues[model_id] = asyncio.Queue(maxsize=self._s.queue_bound)
            self._workers.append(
                asyncio.create_task(self._worker(model_id), name=f"video-{model_id}")
            )

    async def stop(self) -> None:
        for task in self._workers:
            task.cancel()
        for task in self._workers:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._workers.clear()

    def video_ids(self) -> list[str]:
        return list(self._video)

    def busy_models(self) -> set[str]:
        return set(self._running)

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self._records.get(job_id)

    def content_path(self, job_id: str) -> Path | None:
        path = self._s.videos_dir / f"{job_id}.mp4"
        return path if path.is_file() else None

    def submit(
        self,
        model_id: str,
        prompt: str,
        seconds: float | None,
        size: str | None,
        reference: tuple[str, bytes, str] | None,
    ) -> dict[str, Any]:
        if model_id not in self._video:
            raise UnknownModel(model_id)
        params = video_params(self._video[model_id], seconds, size)
        record = {
            "id": f"video-{uuid.uuid4().hex[:16]}",
            "object": "video",
            "model": model_id,
            "status": "queued",
            "progress": 0,
            "created_at": int(time.time()),
            "seconds": str(round(params["num_frames"] / params["fps"])),
            "size": f"{params['width']}x{params['height']}",
        }
        info = self._avail.get(
            model_id, {"available": False, "reason": "not rendered for this profile"}
        )
        if not info["available"]:
            record["status"] = "failed"
            record["error"] = {"message": info["reason"]}
            self._remember(record)
            return record
        try:
            self._queues[model_id].put_nowait(Job(record, prompt, params, reference))
        except asyncio.QueueFull as err:
            raise QueueFull(model_id) from err
        self._remember(record)
        return record

    def _remember(self, record: dict[str, Any]) -> None:
        self._records[record["id"]] = record
        while len(self._records) > self._s.max_records:
            oldest = next(
                (
                    i
                    for i, r in self._records.items()
                    if r["status"] in ("completed", "failed")
                ),
                None,
            )
            if oldest is None:
                break
            del self._records[oldest]

    async def _worker(self, model_id: str) -> None:
        queue = self._queues[model_id]
        while True:
            job = await queue.get()
            try:
                await self._run(model_id, job)
            except (UpstreamError, OSError) as err:
                job.record.update(status="failed", error={"message": str(err)})
            finally:
                self._running.discard(model_id)
                queue.task_done()
                self._prune()

    async def _run(self, model_id: str, job: Job) -> None:
        self._running.add(model_id)
        fields = {
            "prompt": job.prompt,
            "model": model_id,
            **{k: str(v) for k, v in job.params.items()},
        }
        call = asyncio.create_task(self._up.video_sync(model_id, fields, job.reference))
        try:
            while not call.done():
                await asyncio.wait({call}, timeout=POLL_S)
                if (
                    not call.done()
                    and job.record["status"] == "queued"
                    and await self._is_ready(model_id)
                ):
                    job.record["status"] = "in_progress"
            data = call.result()
        finally:
            if not call.done():
                call.cancel()
        job.record["status"] = "in_progress"
        path = self._s.videos_dir / f"{job.record['id']}.mp4"
        path.write_bytes(data)
        self._files[job.record["id"]] = time.time()
        job.record.update(status="completed", progress=100)

    async def _is_ready(self, model_id: str) -> bool:
        try:
            return (await self._up.running()).get(model_id) == "ready"
        except (httpx.HTTPError, ValueError, KeyError):
            return False

    def _prune(self) -> None:
        now = time.time()
        for job_id, made in sorted(self._files.items(), key=lambda kv: kv[1]):
            if now - made > self._s.file_ttl_s or len(self._files) > self._s.max_files:
                (self._s.videos_dir / f"{job_id}.mp4").unlink(missing_ok=True)
                del self._files[job_id]
