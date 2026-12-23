"""Phone alerts through ntfy when a service or app in the registry goes down, and when it is back.

Publishing follows https://docs.ntfy.sh/publish/: POST the message to <server>/<topic> with Title, Priority, Tags
and Click headers, and an access token as `Authorization: Bearer tk_...` when the server asks for one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from email.header import Header
from typing import Any

import httpx

log = logging.getLogger(__name__)

WORKING = ("up", "degraded")
PRIORITY_DOWN = "4"
PRIORITY_BACK = "3"


@dataclass
class _Seen:
    was_up: bool = False
    misses: int = 0
    alerted: bool = False


@dataclass
class StatusAlerts:
    """Reads the connections report every `interval_s` and sends one alert per change.

    A connection that was never up (an app that is not started) stays quiet. One that was up and then misses
    `confirm` checks in a row sends "down"; its next good check sends "back".
    """

    report: Callable[[], Awaitable[dict[str, Any]]]
    client: httpx.AsyncClient
    url: str
    token: str = ""
    click_url: str = ""
    interval_s: float = 60.0
    confirm: int = 2
    _seen: dict[str, _Seen] = field(default_factory=dict)

    async def check(self) -> None:
        body = await self.report()
        for row in body.get("connections", []):
            seen = self._seen.setdefault(row["id"], _Seen())
            if row["state"] in WORKING:
                if seen.alerted:
                    await self._send(row, down=False)
                seen.was_up, seen.misses, seen.alerted = True, 0, False
            elif seen.was_up and not seen.alerted:
                seen.misses += 1
                if seen.misses >= self.confirm:
                    seen.alerted = True
                    await self._send(row, down=True)

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except (
                Exception
            ):  # one bad round must not end the alerts; the next round tries again
                log.exception("status alert round failed")
            await asyncio.sleep(self.interval_s)

    async def _send(self, row: dict[str, Any], down: bool) -> None:
        name = row["name"]
        if down:
            title, text = (
                f"{name} is down",
                row.get("detail") or "It stopped answering.",
            )
        else:
            title, text = f"{name} is back", "It is answering again."
        headers = {
            # ntfy reads RFC 2047 for titles that are not plain ASCII (publish/#message-title).
            "Title": title if title.isascii() else Header(title, "utf-8").encode(),
            "Priority": PRIORITY_DOWN if down else PRIORITY_BACK,
            "Tags": "warning" if down else "white_check_mark",
        }
        if self.click_url:
            headers["Click"] = self.click_url
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            answer = await self.client.post(
                self.url, content=text.encode(), headers=headers
            )
            answer.raise_for_status()
        except httpx.HTTPError as err:
            log.warning(
                "status alert for %s not sent: %s", row["id"], err.__class__.__name__
            )
