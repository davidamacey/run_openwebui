"""Response bodies of the gateway."""

from __future__ import annotations

from pydantic import BaseModel


class ModelStatus(BaseModel):
    value: str


class ModelItem(BaseModel):
    id: str
    object: str = "model"
    name: str
    status: ModelStatus


class ModelList(BaseModel):
    object: str = "list"
    data: list[ModelItem]


class JobError(BaseModel):
    message: str


class VideoJob(BaseModel):
    id: str
    object: str = "video"
    model: str
    status: str
    progress: int
    created_at: int
    seconds: str
    size: str
    error: JobError | None = None


class Accepted(BaseModel):
    id: str
    accepted: bool = True
