#!/usr/bin/env python3
"""Walk through a running LabBoard like a user and save screenshots and an animated GIF.

    python3 -I scripts/app_tour.py <base-url> <out-dir> [--label NAME] [--project KEY]

Steps (each one is recorded as ok or failed in tour.json, so a broken page shows up as a missing frame and a failed step):
dashboard, board, task detail, notes, intake form with validation errors, dashboard and board in dark mode, board on a phone.
Headless Chromium (Playwright). The page must already be running and seeded with demo data. Output: NN-name.png, tour.gif, tour.json.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

LOG = logging.getLogger("app_tour")
SIZE = {"width": 1280, "height": 800}
PHONE = {"width": 390, "height": 844}
GIF_WIDTH = 960
GIF_HEIGHT = 600
FRAME_MS = 1800


def main() -> int:
    """Run the tour."""
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("out_dir")
    parser.add_argument("--label", default="app")
    parser.add_argument("--project", default="LAB")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = args.base_url.rstrip("/")
    steps: list[dict] = []
    frames: list[Path] = []

    def snap(page: Page, name: str) -> None:
        path = out / f"{len(frames) + 1:02d}-{name}.png"
        for attempt in range(3):
            try:
                page.screenshot(path=str(path), full_page=False)
                break
            except Exception:  # noqa: BLE001 - the first capture after launch can fail once
                if attempt == 2:
                    raise
                page.wait_for_timeout(700)
        frames.append(path)

    def step(page: Page, name: str, action) -> None:
        try:
            action()
            page.wait_for_timeout(600)
            snap(page, name)
            steps.append({"step": name, "ok": True})
        except Exception as exc:  # noqa: BLE001 - a failing step is a result, not a crash
            steps.append(
                {"step": name, "ok": False, "error": str(exc).splitlines()[0][:160]}
            )
            LOG.info("step %s failed: %s", name, steps[-1]["error"])

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        context = browser.new_context(viewport=SIZE, color_scheme="light")
        page = context.new_page()
        page.set_default_timeout(5000)

        step(
            page,
            "dashboard",
            lambda: (
                page.goto(f"{base}/"),
                page.wait_for_selector("[data-testid=project-card]"),
            ),
        )
        step(
            page,
            "board",
            lambda: (
                page.goto(f"{base}/projects/{args.project}"),
                page.wait_for_selector("[data-testid=task-card]"),
            ),
        )

        def open_task() -> None:
            page.locator("[data-testid=task-card]").first.locator("a").first.click()
            page.wait_for_selector("[data-testid=comment-input]")

        step(page, "task-detail", open_task)
        step(
            page,
            "notes",
            lambda: (
                page.goto(f"{base}/projects/{args.project}/notes"),
                page.wait_for_selector("[data-testid=note-item]"),
            ),
        )

        def intake_errors() -> None:
            page.goto(f"{base}/intake")
            page.wait_for_selector("[data-testid=intake-form]")
            page.locator("[data-testid=intake-submit]").click()
            page.wait_for_selector("[data-testid=field-error]")

        step(page, "intake-validation", intake_errors)

        def intake_success() -> None:
            form = page.locator("[data-testid=intake-form]")
            form.locator("input[type=text], input:not([type])").first.fill(
                "Tour Tester"
            )
            form.locator("input[type=email]").first.fill("tour@example.com")
            inputs = form.locator("input[type=text], input:not([type])")
            inputs.nth(1).fill("Replace the UPS battery")
            form.locator("textarea").first.fill("The UPS beeps every minute.")
            page.locator("[data-testid=intake-submit]").click()
            page.wait_for_selector("[data-testid=intake-success]")

        step(page, "intake-success", intake_success)

        def dark() -> None:
            page.goto(f"{base}/projects/{args.project}")
            page.wait_for_selector("[data-testid=task-card]")
            page.locator("[data-testid=theme-toggle]").click()

        step(page, "board-dark", dark)
        step(
            page,
            "dashboard-dark",
            lambda: (
                page.goto(f"{base}/"),
                page.wait_for_selector("[data-testid=project-card]"),
            ),
        )

        phone = browser.new_context(
            viewport=PHONE, color_scheme="light", device_scale_factor=2
        ).new_page()
        phone.set_default_timeout(5000)
        step(
            phone,
            "board-phone",
            lambda: (
                phone.goto(f"{base}/projects/{args.project}"),
                phone.wait_for_selector("[data-testid=task-card]"),
            ),
        )
        browser.close()

    gif_frames = []
    for path in frames:
        image = Image.open(path).convert("RGB")
        image.thumbnail((GIF_WIDTH, GIF_HEIGHT))
        canvas = Image.new("RGB", (GIF_WIDTH, GIF_HEIGHT), (24, 26, 32))
        canvas.paste(
            image, ((GIF_WIDTH - image.width) // 2, (GIF_HEIGHT - image.height) // 2)
        )
        gif_frames.append(canvas)
    if gif_frames:
        gif_frames[0].save(
            out / "tour.gif",
            save_all=True,
            append_images=gif_frames[1:],
            duration=FRAME_MS,
            loop=0,
        )
    ok = sum(1 for s in steps if s["ok"])
    (out / "tour.json").write_text(
        json.dumps(
            {
                "label": args.label,
                "steps_ok": ok,
                "steps_total": len(steps),
                "steps": steps,
            },
            indent=2,
        )
        + "\n"
    )
    LOG.info("%s: %d/%d steps ok, %d frames", args.label, ok, len(steps), len(frames))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
