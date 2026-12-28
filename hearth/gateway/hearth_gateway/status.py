"""The model-status feed (contract section 6): registry + llama-swap `/running` + static probes + speech feeds."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from .registry import placement_for
from .upstream import Upstream

STATE_MAP = {
    "starting": "loading",
    "ready": "ready",
    "stopping": "unloading",
    "shutdown": "error",
}
# OpenSpeakers' own words (`GET /api/models/status`): idle, loading, loaded, unloading, failed.
FOREIGN_STATE = {"idle": "stopped", "loaded": "ready", "failed": "error"}
FEED_STATES = {"stopped", "loading", "ready", "unloading", "unavailable", "error"}
SERVICE_KIND = "audio-processing"  # one registry entry stands for a whole service; its models come from the same feed
META_KEYS = (
    "capabilities",
    "summary",
    "best_for",
    "vram_gb",
    "licence",
    "home_use_only",
)


def engine_state(status: int | None) -> tuple[str, bool, str | None]:
    """(state, busy, reason) from the shared audio engine's answer to a named client listing its models."""
    if status == 200:
        return "ready", False, None
    if status == 429:
        return "ready", True, "the shared audio engine is busy; try again shortly"
    reasons = {
        None: "Hearth has no key for the shared audio engine",
        0: "the shared audio engine is not reachable",
        401: "the shared audio engine refused Hearth's key (401)",
        403: "the shared audio engine said this use is refused (403)",
    }
    reason = reasons.get(status, f"the shared audio engine answered {status}")
    return "unavailable", False, reason


def map_state(swap_state: str | None) -> str:
    """llama-swap state -> feed state; a model absent from `/running` is stopped."""
    if swap_state is None:
        return "stopped"
    return STATE_MAP.get(swap_state, "error")


def normalise_foreign(item: dict[str, Any], source: str) -> dict[str, Any]:
    """An entry from another service's status feed, in the shape of ours; missing fields are null, never absent."""
    raw = item.get("state")
    state = FOREIGN_STATE.get(raw, raw)
    if state not in FEED_STATES:
        state = "error"
    vram_mb = item.get("vram_mb")
    if vram_mb is None and item.get("vram_used_gb") is not None:
        vram_mb = round(item["vram_used_gb"] * 1024)
    base = {
        "id": item.get("id"),
        "name": item.get("name") or item.get("id"),
        "kind": item.get("kind", "speech"),
        "state": state,
        "gpu": item.get("gpu"),
        "vram_mb": vram_mb,
        "expected_load_s": item.get("expected_load_s"),
        "since": item.get("since"),
        "busy": bool(item.get("busy", False)),
        "available": state != "unavailable" and item.get("available") is not False,
        "reason": item.get("reason"),
        "source": item.get("source", source),
    }
    return base


class StatusService:
    def __init__(
        self,
        registry: dict[str, Any],
        profile: str,
        availability: dict[str, dict[str, Any]],
        upstream: Upstream,
        busy: Callable[[], set[str]],
        cache_s: float,
        clock: Callable[[], float] = time.time,
    ):
        self._reg = registry
        self._profile = profile
        self._avail = availability
        self._up = upstream
        self._busy = busy
        self._cache_s = cache_s
        self._clock = clock
        self._cached: tuple[float, dict[str, Any]] | None = None
        self._since: dict[str, tuple[str, int]] = {}

    def _entry(
        self, model_id: str, state: str, busy: bool, reason: str | None, now: int
    ) -> dict[str, Any]:
        spec = self._reg["models"][model_id]
        place = placement_for(self._reg, model_id, self._profile)
        known = self._since.get(model_id)
        if known is None or known[0] != state:
            self._since[model_id] = (state, now)
        return {
            "id": model_id,
            "name": spec["name"],
            "kind": spec["kind"],
            "state": state,
            "gpu": place["gpu"] if place else None,
            "vram_mb": place["vram_mb"] if place else None,
            "expected_load_s": spec.get("expected_load_s"),
            "since": self._since[model_id][1],
            "busy": busy,
            "available": state != "unavailable",
            "reason": reason,
            "source": "llama-swap" if spec["route"] != "static" else "static",
            **self._meta(model_id),
        }

    def _meta(self, model_id: str) -> dict[str, Any]:
        spec = self._reg["models"][model_id]
        meta = {k: spec.get(k) for k in META_KEYS}
        meta["capabilities"] = list(spec.get("capabilities", []))
        meta["voices_endpoint"] = (
            f"/v1/hearth/models/{model_id}/voices" if spec.get("voices_url") else None
        )
        return meta

    async def _swap_states(self) -> tuple[dict[str, str], bool]:
        try:
            return await self._up.running(), True
        except (httpx.HTTPError, json.JSONDecodeError, KeyError):
            return {}, False

    async def _foreign(
        self, url: str, token_env: str | None
    ) -> list[dict[str, Any]] | None:
        try:
            return await self._up.fetch_feed(url, token_env)
        except (httpx.HTTPError, json.JSONDecodeError):
            return None

    async def _static_entries(
        self, model_id: str, now: int, feeds: dict[str, list[dict[str, Any]] | None]
    ) -> list[dict[str, Any]]:
        spec = self._reg["models"][model_id]
        url = spec.get("status_url")
        if url:
            if url not in feeds:
                feeds[url] = await self._foreign(url, spec.get("token_env"))
            items = feeds[url]
            if items is None:
                return [
                    self._entry(
                        model_id,
                        "error",
                        False,
                        "its status feed is not reachable",
                        now,
                    )
                ]
            if spec["kind"] == SERVICE_KIND:
                return [
                    self._entry(
                        model_id,
                        "ready",
                        any(bool(i.get("busy")) for i in items),
                        None,
                        now,
                    )
                ]
            mine = next((i for i in items if i.get("id") == model_id), None)
            if mine is None:
                return [
                    self._entry(
                        model_id,
                        "unavailable",
                        False,
                        "not reported by its service",
                        now,
                    )
                ]
            theirs = normalise_foreign(mine, "feed")
            merged = self._entry(
                model_id,
                theirs["state"],
                bool(mine.get("busy")),
                mine.get("reason"),
                now,
            )
            merged["source"] = theirs["source"]
            merged["available"] = theirs["available"]
            if mine.get("vram_used_gb") is not None:
                merged["vram_mb"] = round(mine["vram_used_gb"] * 1024)
            if spec["kind"] == "sound":
                # The app chooses its own card and knows what each model can take.
                merged.update(
                    gpu=mine.get("gpu"),
                    limits=mine.get("limits"),
                    licence_info=mine.get("licence"),
                )
            return [merged]
        health = spec.get("health_url")
        if spec.get("on_shared_engine"):
            answer = await self._up.key_status(health, spec["token_env"])
            state, busy, reason = engine_state(answer)
            return [self._entry(model_id, state, busy, reason, now)]
        ok = bool(health) and await self._up.probe(health)
        return [
            self._entry(
                model_id,
                "ready" if ok else "error",
                False,
                None if ok else "health check failed",
                now,
            )
        ]

    def _unlisted(
        self, feeds: dict[str, list[dict[str, Any]] | None]
    ) -> list[dict[str, Any]]:
        """Models a service reports that the registry does not list: shown, never hardcoded here.

        A voice model among them has no placement, so Hearth has no GPU room for it and it is not available.
        Other services (OpenAudio) manage their own models and are shown as they report them.
        """
        known = set(self._reg["models"])
        extra = []
        for items in feeds.values():
            for item in items or []:
                if item.get("id") not in known and item.get("id"):
                    entry = normalise_foreign(item, "feed")
                    entry.update({k: item.get(k) for k in META_KEYS})
                    if isinstance(entry["licence"], dict):
                        entry["licence_info"] = entry["licence"]
                        entry["licence"] = entry["licence"].get("id")
                    if entry["kind"] == "sound":
                        entry["limits"] = item.get("limits")
                    entry["capabilities"] = list(item.get("capabilities") or [])
                    entry["voices_endpoint"] = None
                    if entry["kind"] == "speech":
                        entry.update(
                            state="unavailable",
                            available=False,
                            gpu=None,
                            vram_mb=None,
                            reason=f"not set up in Hearth's {self._profile} profile",
                        )
                    extra.append(entry)
        return extra

    async def feed(self) -> dict[str, Any]:
        now_f = self._clock()
        if self._cached and now_f - self._cached[0] < self._cache_s:
            return self._cached[1]
        now = int(now_f)
        states, swap_ok = await self._swap_states()
        busy = self._busy()
        entries: list[dict[str, Any]] = []
        feeds: dict[str, list[dict[str, Any]] | None] = {}
        for model_id, spec in self._reg["models"].items():
            info = self._avail.get(
                model_id,
                {"available": False, "reason": "not rendered for this profile"},
            )
            if not info["available"]:
                entries.append(
                    self._entry(model_id, "unavailable", False, info["reason"], now)
                )
            elif spec["route"] == "static":
                entries.extend(await self._static_entries(model_id, now, feeds))
            elif not swap_ok:
                entries.append(
                    self._entry(
                        model_id, "error", False, "llama-swap is not reachable", now
                    )
                )
            else:
                entries.append(
                    self._entry(
                        model_id,
                        map_state(states.get(model_id)),
                        model_id in busy,
                        None,
                        now,
                    )
                )
        entries.extend(self._unlisted(feeds))
        body = {
            "profile": self._profile,
            "updated_at": now,
            "pools": self._pools(entries),
            "models": entries,
        }
        self._cached = (now_f, body)
        return body

    def _pools(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        live = {"loading", "ready", "unloading"}
        pools = []
        for name, limit in self._reg["profiles"][self._profile]["pools"].items():
            gpu = int(name[3:])
            used = sum(
                e["vram_mb"] or 0
                for e in entries
                if e["state"] in live
                and e["gpu"] == gpu
                and e.get("source") == "llama-swap"
            )
            pools.append({"name": name, "gpu": gpu, "limit_mb": limit, "used_mb": used})
        return pools

    def invalidate(self) -> None:
        self._cached = None
