"""Pass-through of the music and sound service's job API under /v1/sound (OpenSoundRoom's `/v1`).

The app owns the jobs, files and licences; nothing is held here, so a gateway restart loses nothing. Only the named
routes exist, every request and answer has a size and time limit, and the paths in its answers are rewritten to ours.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from .upstream import Upstream

log = logging.getLogger(__name__)

PREFIX = "/v1/sound"
MAX_BODY_BYTES = 64 * 1024
MAX_ANSWER_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_BYTES = 512 * 1024 * 1024
TIMEOUT_S = 15.0
SUBMIT_TIMEOUT_S = 150.0  # the service waits at most 120 s for `wait_s`
FILE_TIMEOUT_S = 60.0  # for each chunk, not for the whole file
SEARCH_PARAMS = ("q", "kind", "source", "cursor", "limit")
REQUEST_HEADERS = ("content-type", "idempotency-key")
FILE_REQUEST_HEADERS = ("range", "if-range", "if-none-match")
FILE_HEADERS = (
    "content-type",
    "content-length",
    "content-range",
    "content-disposition",
    "accept-ranges",
    "etag",
)

router = APIRouter(prefix=PREFIX)


class OutputTooLarge(RuntimeError):
    """A file went past the limit after its headers were sent; the transfer is broken off."""


class _Refused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.response = JSONResponse(
            {"code": code, "message": message}, status_code=status
        )


def _unreachable(err: httpx.HTTPError) -> _Refused:
    log.warning("the sound service: %s", err.__class__.__name__)
    what = (
        "did not answer in time"
        if isinstance(err, httpx.TimeoutException)
        else "is not answering"
    )
    return _Refused(502, "source_unavailable", f"the music and sound service {what}")


def _point_here(body: Any) -> Any:
    """The service's own paths (`/v1/jobs/..`, `/v1/outputs/..`) as this gateway serves them."""
    if not isinstance(body, dict):
        return body
    if str(body.get("poll", "")).startswith("/v1/jobs/"):
        body["poll"] = PREFIX + body["poll"].removeprefix("/v1")
    for output in body.get("outputs") or []:
        if str(output.get("url", "")).startswith("/v1/outputs/"):
            output["url"] = PREFIX + output["url"].removeprefix("/v1")
    return body


class SoundService:
    """Where the sound service is and which token it takes, from the registry's default music model."""

    def __init__(self, registry: dict[str, Any], upstream: Upstream):
        spec = registry["models"].get(registry["defaults"].get("music", ""), {})
        self.base_url: str | None = spec.get("base_url", "").rstrip("/") or None
        self._token_env: str | None = spec.get("token_env")
        self._up = upstream

    async def _open(
        self, request: Request, method: str, path: str, timeout_s: float, **kwargs: Any
    ) -> httpx.Response:
        if self.base_url is None:
            raise _Refused(503, "not_ready", "music and sound are not set up")
        wanted = kwargs.pop("forward", REQUEST_HEADERS)
        headers = {n: request.headers[n] for n in wanted if n in request.headers}
        try:
            response = await self._up.open(
                method,
                self.base_url + path,
                self._token_env,
                timeout_s,
                headers={**headers, "accept-encoding": "identity"},
                **kwargs,
            )
        except httpx.HTTPError as err:
            raise _unreachable(err) from err
        if response.status_code in (401, 403):
            await response.aclose()
            raise _Refused(
                502,
                "token_required",
                "the sound service refused Hearth's token; check OPENSOUNDROOM_API_TOKEN",
            )
        return response

    async def relay(
        self,
        request: Request,
        method: str,
        path: str,
        timeout_s: float = TIMEOUT_S,
        **kwargs: Any,
    ) -> Response:
        """One JSON call, passed back with the service's status."""
        try:
            response = await self._open(request, method, path, timeout_s, **kwargs)
            try:
                body = await _read(response)
            finally:
                await response.aclose()
        except _Refused as refused:
            return refused.response
        headers = {}
        if "retry-after" in response.headers:
            headers["Retry-After"] = response.headers["retry-after"]
        try:
            parsed = httpx.Response(200, content=body).json()
        except ValueError:
            return _Refused(
                502,
                "source_unavailable",
                "the sound service gave an answer that is not JSON",
            ).response
        return JSONResponse(
            _point_here(parsed), status_code=response.status_code, headers=headers
        )

    async def file(self, request: Request, output_id: UUID) -> Response:
        try:
            response = await self._open(
                request,
                "GET",
                f"/outputs/{output_id}",
                FILE_TIMEOUT_S,
                forward=FILE_REQUEST_HEADERS,
            )
        except _Refused as refused:
            return refused.response
        if int(response.headers.get("content-length") or 0) > MAX_OUTPUT_BYTES:
            await response.aclose()
            return _Refused(
                502, "source_unavailable", "that file is too large to pass on"
            ).response
        return StreamingResponse(
            _bounded(response),
            status_code=response.status_code,
            headers={
                n: response.headers[n] for n in FILE_HEADERS if n in response.headers
            },
            background=BackgroundTask(response.aclose),
        )


async def _read(response: httpx.Response) -> bytes:
    body = bytearray()
    try:
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_ANSWER_BYTES:
                raise _Refused(
                    502, "source_unavailable", "the sound service's answer is too large"
                )
    except httpx.HTTPError as err:
        raise _unreachable(err) from err
    return bytes(body)


async def _bounded(response: httpx.Response) -> AsyncIterator[bytes]:
    sent = 0
    try:
        async for chunk in response.aiter_raw():
            sent += len(chunk)
            if sent > MAX_OUTPUT_BYTES:
                raise OutputTooLarge("the file is over the limit")
            yield chunk
    finally:
        await response.aclose()


def _service(request: Request) -> SoundService:
    return request.app.state.sound


@router.get("/operations")
async def operations(request: Request) -> Response:
    return await _service(request).relay(request, "GET", "/operations")


@router.post("/jobs")
async def submit_job(request: Request) -> Response:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return _Refused(413, "bad_params", "the request is too large").response
    return await _service(request).relay(
        request, "POST", "/jobs", SUBMIT_TIMEOUT_S, content=bytes(body)
    )


@router.get("/jobs/{job_id}")
async def read_job(request: Request, job_id: UUID) -> Response:
    return await _service(request).relay(request, "GET", f"/jobs/{job_id}")


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(request: Request, job_id: UUID) -> Response:
    return await _service(request).relay(request, "POST", f"/jobs/{job_id}/cancel")


@router.get("/library/search")
async def search_library(request: Request) -> Response:
    params = {k: v for k, v in request.query_params.multi_items() if k in SEARCH_PARAMS}
    return await _service(request).relay(
        request, "GET", "/library/search", params=params
    )


@router.get("/outputs/{output_id}")
async def read_output(request: Request, output_id: UUID) -> Response:
    return await _service(request).file(request, output_id)
