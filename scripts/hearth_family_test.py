#!/usr/bin/env python3
"""Family test: a phone-sized browser asks for an image and a video with no settings, then opens the gallery.

    HEARTH_TEST_EMAIL=... HEARTH_TEST_PASSWORD=... \
        python3 -I scripts/hearth_family_test.py "${HEARTH_PUBLIC_URL}" docs/test_results/hearth/<stamp>

Use the public URL (never 127.0.0.1:8010, which stops working once HEARTH_BIND_ADDR is the LAN address) and a
non-admin account, so tool visibility is checked too. Steps are recorded as ok or failed in result.json with a
screenshot each; the exit code is 1 if any failed. Waits up to 10 min for the image and 30 min for the video.
Needs Playwright (shared venv); run by the coordinator in the test wave, not by lane checks.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

LOG = logging.getLogger("hearth_family_test")
PHONE = {"width": 390, "height": 844}
IMAGE_PROMPT = "a watercolour of our dog on a beach"
VIDEO_PROMPT = "a 5 second video of waves"
IMAGE_WAIT_MS = 10 * 60 * 1000
VIDEO_WAIT_MS = 30 * 60 * 1000
FILE_IMG = "img[src*='/api/v1/files/']"


def send(page: Page, prompt: str) -> None:
    """Type and send like a person, and fail at once if the message never left the composer."""
    # The composer accepts text before the model list has loaded, and a send made then is lost.
    page.wait_for_timeout(3000)
    page.click("#chat-input")
    page.keyboard.type(prompt)
    page.wait_for_timeout(800)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1500)
    if page.locator("#send-message-button").count():
        page.click("#send-message-button")
    page.wait_for_function(
        "prompt => !document.querySelector('#chat-input').innerText.includes(prompt)",
        arg=prompt,
        timeout=15000,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("base_url")
    parser.add_argument("out_dir")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    email = os.environ.get("HEARTH_TEST_EMAIL", "")
    password = os.environ.get("HEARTH_TEST_PASSWORD", "")
    if not email or not password:
        LOG.error(
            "set HEARTH_TEST_EMAIL and HEARTH_TEST_PASSWORD (a non-admin test account)"
        )
        return 2
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = args.base_url.rstrip("/")
    steps: list[dict] = []

    def step(page: Page, name: str, action) -> bool:
        started = time.monotonic()
        try:
            action()
            ok, error = True, ""
        except PlaywrightError as exc:  # a failing step is a result, not a crash
            ok, error = False, str(exc).splitlines()[0][:200]
            LOG.info("step %s failed: %s", name, error)
        page.screenshot(path=str(out / f"{len(steps) + 1:02d}-{name}.png"))
        steps.append(
            {
                "step": name,
                "ok": ok,
                "error": error,
                "seconds": round(time.monotonic() - started),
            }
        )
        return ok

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        page.set_default_timeout(15000)

        def sign_in() -> None:
            page.goto(f"{base}/auth")
            page.fill("#email", email)
            page.fill("#password", password)
            page.click("button[type=submit]")
            page.wait_for_selector("#chat-input")

        if step(page, "sign-in", sign_in):
            step(
                page,
                "image-reply",
                lambda: (
                    send(page, IMAGE_PROMPT),
                    page.wait_for_selector(FILE_IMG, timeout=IMAGE_WAIT_MS),
                ),
            )
            page.goto(f"{base}/")
            page.wait_for_selector("#chat-input")
            step(
                page,
                "video-reply",
                lambda: (
                    send(page, VIDEO_PROMPT),
                    page.wait_for_selector("video", timeout=VIDEO_WAIT_MS),
                ),
            )
            step(page, "gallery-opens", lambda: page.goto(f"{base}/library/media"))
            step(
                page,
                "gallery-image-tile",
                lambda: page.wait_for_selector("button[aria-label^='image:']"),
            )
            step(
                page,
                "gallery-video-tile",
                lambda: page.wait_for_selector("button[aria-label^='video:']"),
            )
        browser.close()

    result = {
        "base_url": base,
        "viewport": PHONE,
        "steps": steps,
        "passed": all(s["ok"] for s in steps),
    }
    (out / "result.json").write_text(json.dumps(result, indent=2))
    LOG.info("%s", "PASS" if result["passed"] else "FAIL")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
