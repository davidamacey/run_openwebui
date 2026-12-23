"""Status alerts: one ntfy message when a connection that was up goes down, one when it is back."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from hearth_gateway.alerts import StatusAlerts
from hearth_gateway.app import create_app
from hearth_gateway.settings import Settings

NTFY = "http://ntfy/hearth-status"


def _rows(**states: str) -> dict:
    return {
        "connections": [
            {"id": key, "name": f"App {key}", "state": state, "detail": f"{key} detail"}
            for key, state in states.items()
        ]
    }


class Feed:
    def __init__(self, *reports: dict):
        self.reports = list(reports)

    async def __call__(self) -> dict:
        return self.reports.pop(0)


async def _run(feed: Feed, rounds: int, **extra) -> list[httpx.Request]:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(NTFY).respond(200)
        async with httpx.AsyncClient() as client:
            alerts = StatusAlerts(feed, client, NTFY, **extra)
            for _ in range(rounds):
                await alerts.check()
        return [call.request for call in route.calls]


def test_down_twice_in_a_row_sends_one_alert_and_back_sends_one_more():
    feed = Feed(
        _rows(a="up"),
        _rows(a="down"),
        _rows(a="not_running"),
        _rows(a="down"),
        _rows(a="up"),
        _rows(a="up"),
    )
    sent = asyncio.run(_run(feed, 6))
    assert [r.headers["Title"] for r in sent] == ["App a is down", "App a is back"]
    assert sent[0].headers["Priority"] == "4" and sent[0].headers["Tags"] == "warning"
    assert sent[0].content == b"a detail"
    assert sent[1].headers["Priority"] == "3"


def test_one_missed_check_sends_nothing():
    feed = Feed(_rows(a="up"), _rows(a="down"), _rows(a="up"), _rows(a="down"))
    assert asyncio.run(_run(feed, 4)) == []


def test_degraded_counts_as_working():
    feed = Feed(_rows(a="up"), _rows(a="degraded"), _rows(a="degraded"))
    assert asyncio.run(_run(feed, 3)) == []


def test_an_app_that_was_never_up_stays_quiet():
    feed = Feed(_rows(a="not_running"), _rows(a="not_running"), _rows(a="down"))
    assert asyncio.run(_run(feed, 3)) == []


def test_token_and_click_link_are_sent_when_set():
    feed = Feed(_rows(a="up"), _rows(a="down"), _rows(a="down"))
    (sent,) = asyncio.run(
        _run(feed, 3, token="tk_test", click_url="http://hearth.example:8010")
    )
    assert sent.headers["Authorization"] == "Bearer tk_test"
    assert sent.headers["Click"] == "http://hearth.example:8010"


def test_no_token_sends_no_authorization_header():
    feed = Feed(_rows(a="up"), _rows(a="down"), _rows(a="down"))
    (sent,) = asyncio.run(_run(feed, 3))
    assert "Authorization" not in sent.headers and "Click" not in sent.headers


def test_a_name_outside_ascii_is_sent_encoded():
    report = {"connections": [{"id": "a", "name": "Café camera", "state": "up"}]}
    down = {"connections": [{"id": "a", "name": "Café camera", "state": "down"}]}
    (sent,) = asyncio.run(_run(Feed(report, down, down), 3))
    assert sent.headers["Title"].startswith("=?utf-8?")


def test_an_ntfy_error_is_logged_and_alerts_go_on(caplog):
    async def go() -> int:
        with respx.mock() as mock:
            route = mock.post(NTFY).mock(side_effect=httpx.ConnectError("no ntfy"))
            async with httpx.AsyncClient() as client:
                feed = Feed(
                    _rows(a="up", b="up"),
                    _rows(a="down", b="up"),
                    _rows(a="down", b="down"),
                )
                alerts = StatusAlerts(feed, client, NTFY, confirm=1)
                for _ in range(3):
                    await alerts.check()
            return route.call_count

    assert asyncio.run(go()) == 2
    assert "not sent: ConnectError" in caplog.text


def test_a_failed_round_does_not_stop_the_loop():
    calls = 0

    async def report() -> dict:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("gateway hiccup")
        if calls == 3:
            raise asyncio.CancelledError
        return _rows(a="up")

    async def go() -> None:
        async with httpx.AsyncClient() as client:
            await StatusAlerts(report, client, NTFY, interval_s=0).run()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(go())
    assert calls == 3


def test_settings_read_the_ntfy_address_token_and_link():
    cfg = Settings.from_env(
        {
            "HEARTH_API_KEY": "k",
            "HEARTH_NTFY_URL": NTFY,
            "HEARTH_NTFY_TOKEN": "tk_x",
            "HEARTH_PUBLIC_URL": "http://hearth.example:8010",
        }
    )
    assert (cfg.ntfy_url, cfg.ntfy_token, cfg.alert_click_url) == (
        NTFY,
        "tk_x",
        "http://hearth.example:8010",
    )
    assert Settings.from_env({"HEARTH_API_KEY": "k"}).ntfy_url == ""


@pytest.mark.parametrize("url", ["", NTFY])
def test_the_gateway_starts_and_stops_with_and_without_alerts(stack, url):
    cfg = Settings(**{**stack.__dict__, "ntfy_url": url, "alert_interval_s": 3600.0})
    with respx.mock(assert_all_called=False) as mock:
        mock.route().pass_through()
        with TestClient(create_app(cfg)) as client:
            assert client.get("/health").status_code == 200
