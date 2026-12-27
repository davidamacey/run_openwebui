"""HTTP routes only; the work lives in jobs.py, status.py and upstream.py."""

from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Annotated, Any

import httpx
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .jobs import JobService, QueueFull, UnknownModel
from .schemas import Accepted, ModelItem, ModelList, ModelStatus, VideoJob

log = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


def require_key(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    if creds is None or not secrets.compare_digest(
        creds.credentials, request.app.state.settings.api_key
    ):
        raise HTTPException(
            status_code=401,
            detail="invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )


public = APIRouter()
router = APIRouter(dependencies=[Depends(require_key)])


@public.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/v1/models", response_model=ModelList)
async def list_models(request: Request) -> ModelList:
    feed = await request.app.state.status.feed()
    state = {m["id"]: m["state"] for m in feed["models"]}
    jobs: JobService = request.app.state.jobs
    registry = request.app.state.registry["models"]
    data = [
        ModelItem(
            id=i,
            name=registry[i]["name"],
            status=ModelStatus(
                value="loaded" if state.get(i) == "ready" else "unloaded"
            ),
        )
        for i in jobs.video_ids()
    ]
    return ModelList(data=data)


@router.post("/v1/videos", response_model=VideoJob, response_model_exclude_none=True)
async def create_video(
    request: Request,
    model: Annotated[str, Form()],
    prompt: Annotated[str, Form(min_length=1)],
    seconds: Annotated[float | None, Form(gt=0)] = None,
    size: Annotated[str | None, Form(pattern=r"^\d+x\d+$")] = None,
    input_reference: Annotated[UploadFile | None, File()] = None,
) -> Any:
    reference = None
    if input_reference is not None:
        reference = (
            input_reference.filename or "reference",
            await input_reference.read(),
            input_reference.content_type or "image/png",
        )
    try:
        record = request.app.state.jobs.submit(model, prompt, seconds, size, reference)
    except UnknownModel as err:
        raise HTTPException(
            status_code=404, detail=f"unknown video model {model!r}"
        ) from err
    except QueueFull as err:
        retry = str(request.app.state.settings.retry_after_s)
        raise HTTPException(
            status_code=429,
            detail="too many videos waiting",
            headers={"Retry-After": retry},
        ) from err
    request.app.state.status.invalidate()
    return record


@router.get(
    "/v1/videos/{video_id}", response_model=VideoJob, response_model_exclude_none=True
)
async def get_video(request: Request, video_id: str) -> Any:
    record = request.app.state.jobs.get(video_id)
    if record is None:
        raise HTTPException(status_code=404, detail="no such video")
    return record


@router.get("/v1/videos/{video_id}/content")
async def video_content(request: Request, video_id: str) -> FileResponse:
    path = request.app.state.jobs.content_path(video_id)
    if path is None:
        raise HTTPException(
            status_code=404, detail="the video is not ready or was removed"
        )
    return FileResponse(path, media_type="video/mp4")


@router.get("/v1/hearth/status")
async def hearth_status(request: Request) -> JSONResponse:
    return JSONResponse(await request.app.state.status.feed())


@router.get("/v1/hearth/connections")
async def hearth_connections(request: Request) -> JSONResponse:
    return JSONResponse(await request.app.state.connections.report())


@router.get("/v1/hearth/models/{model_id}/voices")
async def model_voices(request: Request, model_id: str) -> JSONResponse:
    """The service's live voice list (built-in and cloned), passed through unchanged."""
    spec = request.app.state.registry["models"].get(model_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="unknown model")
    if not spec.get("voices_url"):
        raise HTTPException(status_code=404, detail="this model has no voices")
    try:
        return JSONResponse(
            await request.app.state.upstream.get_json(
                spec["voices_url"], spec.get("token_env")
            )
        )
    except (httpx.HTTPError, ValueError) as err:
        raise HTTPException(
            status_code=502, detail="the speech service did not answer"
        ) from err


def _swappable(request: Request, model_id: str) -> None:
    spec = request.app.state.registry["models"].get(model_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="unknown model")
    if spec["route"] == "static":
        raise HTTPException(
            status_code=409, detail="this model is not started by Hearth"
        )


async def _warm(app: FastAPI, model_id: str) -> None:
    try:
        await app.state.upstream.warm(model_id)
    except httpx.HTTPError as err:
        log.warning("warm-up of %s failed: %s", model_id, err.__class__.__name__)
    finally:
        app.state.status.invalidate()


@router.post(
    "/v1/hearth/models/{model_id}/load", status_code=202, response_model=Accepted
)
async def load_model(request: Request, model_id: str) -> Accepted:
    _swappable(request, model_id)
    task = asyncio.create_task(_warm(request.app, model_id))
    request.app.state.background.add(task)
    task.add_done_callback(request.app.state.background.discard)
    return Accepted(id=model_id)


@router.post("/v1/hearth/models/{model_id}/unload", response_model=Accepted)
async def unload_model(request: Request, model_id: str) -> Accepted:
    _swappable(request, model_id)
    if model_id in request.app.state.jobs.busy_models():
        raise HTTPException(
            status_code=409, detail="a video is being made on this model"
        )
    try:
        await request.app.state.upstream.unload(model_id)
    except httpx.HTTPError as err:
        raise HTTPException(
            status_code=502, detail="llama-swap did not unload the model"
        ) from err
    request.app.state.status.invalidate()
    return Accepted(id=model_id)
