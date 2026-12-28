"""Application factory: loads the registry, builds the services and mounts the routes."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI

from .alerts import StatusAlerts
from .connections import ConnectionService
from .jobs import JobService
from .registry import apply_audio_engine, load_registry, load_schema
from .routes import public, require_key, router
from .settings import Settings
from .sound import SoundService
from .sound import router as sound_router
from .status import StatusService
from .upstream import Upstream


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        registry = apply_audio_engine(
            load_registry(cfg.registry_path, load_schema(cfg.schema_path)),
            {"HEARTH_AUDIO_ENGINE": cfg.audio_engine},
        )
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
            cfg.swap_url, cfg.api_key, cfg.probe_timeout_s, timeout, cfg.service_tokens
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
            availability,
            upstream,
            cfg.connection_timeout_s,
            cfg.connection_slow_s,
            cfg.connections_cache_s,
        )
        await jobs.start()
        app.state.connections = connections
        app.state.sound = SoundService(registry, upstream)
        app.state.registry, app.state.upstream, app.state.jobs, app.state.status = (
            registry,
            upstream,
            jobs,
            status,
        )
        app.state.background = set[asyncio.Task[None]]()
        alerts_client, alerts_task = None, None
        if cfg.ntfy_url:
            alerts_client = httpx.AsyncClient(timeout=10.0)
            alerts = StatusAlerts(
                connections.report,
                alerts_client,
                cfg.ntfy_url,
                cfg.ntfy_token,
                cfg.alert_click_url,
                cfg.alert_interval_s,
            )
            alerts_task = asyncio.create_task(alerts.run(), name="status-alerts")
        try:
            yield
        finally:
            if alerts_task is not None:
                alerts_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await alerts_task
            if alerts_client is not None:
                await alerts_client.aclose()
            await jobs.stop()
            await upstream.aclose()

    app = FastAPI(title="Hearth gateway", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.include_router(public)
    app.include_router(router)
    app.include_router(sound_router, dependencies=[Depends(require_key)])
    return app
