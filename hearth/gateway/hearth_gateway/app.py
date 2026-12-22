"""Application factory: loads the registry, builds the services and mounts the routes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from .connections import ConnectionService
from .jobs import JobService
from .registry import load_registry, load_schema
from .routes import public, router
from .settings import Settings
from .status import StatusService
from .upstream import Upstream


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        registry = load_registry(cfg.registry_path, load_schema(cfg.schema_path))
        listed = json.loads(
            (cfg.generated_dir / "availability.json").read_text(encoding="utf-8")
        )
        availability = {item["id"]: item for item in listed}
        timeout = httpx.Timeout(
            connect=cfg.video_connect_timeout_s,
            read=cfg.video_read_timeout_s,
            write=60.0,
            pool=10.0,
        )
        upstream = Upstream(
            cfg.swap_url, cfg.api_key, cfg.probe_timeout_s, timeout, cfg.service_token
        )
        jobs = JobService(cfg, registry, availability, upstream)
        status = StatusService(
            registry,
            cfg.profile,
            availability,
            upstream,
            jobs.busy_models,
            cfg.status_cache_s,
        )
        connections = ConnectionService(
            registry,
            upstream,
            cfg.connection_timeout_s,
            cfg.connection_slow_s,
            cfg.connections_cache_s,
        )
        await jobs.start()
        app.state.connections = connections
        app.state.registry, app.state.upstream, app.state.jobs, app.state.status = (
            registry,
            upstream,
            jobs,
            status,
        )
        app.state.background = set[asyncio.Task[None]]()
        try:
            yield
        finally:
            await jobs.stop()
            await upstream.aclose()

    app = FastAPI(title="Hearth gateway", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.include_router(public)
    app.include_router(router)
    return app
