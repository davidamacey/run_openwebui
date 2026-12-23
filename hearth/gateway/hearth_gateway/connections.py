"""Health of the services and apps the Hearth tools depend on (`connections:` in the registry)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from .upstream import Upstream

log = logging.getLogger(__name__)

SIGN_IN_CHECKED_BY_TOOL = "Reachable; sign-in is checked by the tool."
AUTH_STATUSES = (401, 403)


def _row(
    conn: dict[str, Any],
    state: str,
    detail: str | None,
    latency_ms: int | None,
) -> dict[str, Any]:
    return {
        "id": conn["id"],
        "name": conn["name"],
        "kind": conn["kind"],
        "state": state,
        "detail": detail,
        "latency_ms": latency_ms,
        "used_by": list(conn["used_by"]),
    }


class ConnectionService:
    def __init__(
        self,
        registry: dict[str, Any],
        availability: dict[str, dict[str, Any]],
        upstream: Upstream,
        timeout_s: float,
        slow_s: float,
        cache_s: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        # A connection to a model that is switched off or not placed is left out: it is not broken.
        self._conns = [
            conn
            for conn in registry.get("connections", [])
            if "model" not in conn
            or availability.get(conn["model"], {}).get("available")
        ]
        self._up = upstream
        self._timeout = timeout_s
        self._slow = slow_s
        self._cache_s = cache_s
        self._clock = clock
        self._cached: tuple[float, dict[str, Any]] | None = None
        self._lock = asyncio.Lock()

    async def report(self) -> dict[str, Any]:
        async with self._lock:
            now = self._clock()
            if self._cached and now - self._cached[0] < self._cache_s:
                return self._cached[1]
            rows: list[dict[str, Any] | None] = [None] * len(self._conns)
            async with asyncio.TaskGroup() as group:
                for i, conn in enumerate(self._conns):
                    group.create_task(self._fill(rows, i, conn))
            body = {
                "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "connections": rows,
            }
            self._cached = (self._clock(), body)
            return body

    async def _fill(
        self, rows: list[dict[str, Any] | None], index: int, conn: dict[str, Any]
    ) -> None:
        rows[index] = await self._probe(conn)

    async def _probe(self, conn: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        try:
            async with asyncio.timeout(self._timeout):
                status = await self._up.status_of(conn["health_url"], self._timeout)
        except httpx.ConnectError:
            return _row(conn, "not_running", "Not running right now.", None)
        except (TimeoutError, httpx.TimeoutException):
            return _row(conn, "down", "Did not answer in time.", None)
        except (httpx.HTTPError, httpx.InvalidURL, OSError) as err:
            log.warning("probe of %s failed: %s", conn["id"], err.__class__.__name__)
            return _row(conn, "down", "Could not be checked.", None)
        ms = int((time.monotonic() - started) * 1000)
        return self._classify(conn, status, ms)

    def _classify(self, conn: dict[str, Any], status: int, ms: int) -> dict[str, Any]:
        if status in AUTH_STATUSES:
            if conn.get("expect_auth"):
                return _row(conn, "up", SIGN_IN_CHECKED_BY_TOOL, ms)
            return _row(conn, "degraded", "Answered, but asked for a sign-in.", ms)
        if status >= 500:
            return _row(conn, "degraded", "Answered, but reported a problem.", ms)
        if not 200 <= status < 300:
            return _row(conn, "degraded", "Answered, but not as expected.", ms)
        if ms > self._slow * 1000:
            return _row(conn, "degraded", "Answered, but slowly.", ms)
        return _row(conn, "up", None, ms)
