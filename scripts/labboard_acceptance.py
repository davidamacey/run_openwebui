"""Acceptance checks for LabBoard v2 (docs/design/labboard2_SPEC.md) against a running stack: the same objective score for every model.

  labboard_acceptance.py --api http://127.0.0.1:18100 --frontend http://127.0.0.1:18101 --out-dir results/ [--compose-dir REPO]

API checks follow the contract in SPEC.md section 3. Frontend checks load the pages in headless Chromium (data-testid elements from section 4) and run a
colour test on screenshots (the v1 app was plain black and white). Prints one line per check and writes `acceptance.json`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image

KEY = "ACC"
RESULTS: list[dict[str, Any]] = []
STATE: dict[str, Any] = {}
CHECKS: list[tuple[str, Callable[[], None]]] = []


def check(name: str) -> Callable[[Callable[[], None]], Callable[[], None]]:
    def register(fn: Callable[[], None]) -> Callable[[], None]:
        CHECKS.append((name, fn))
        return fn

    return register


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, raw.decode(errors="ignore")


api: Api


def expect(status: int, want: int | tuple[int, ...], what: str) -> None:
    ok = status in want if isinstance(want, tuple) else status == want
    assert ok, f"{what}: got HTTP {status}, wanted {want}"


def task(ref_or_id: str) -> dict[str, Any]:
    status, body = api.call("GET", f"/api/tasks/{ref_or_id}")
    expect(status, 200, f"GET task {ref_or_id}")
    return body


def make_task(**fields: Any) -> dict[str, Any]:
    status, body = api.call("POST", f"/api/projects/{KEY}/tasks", fields)
    expect(status, 201, f"create task {fields}")
    return body


@check("health")
def _health() -> None:
    status, body = api.call("GET", "/health")
    expect(status, 200, "health")
    assert body.get("status") == "ok", body


@check("project_create_and_get")
def _project() -> None:
    api.call("DELETE", f"/api/projects/{KEY}")  # leftover from an earlier run
    status, body = api.call(
        "POST", "/api/projects", {"key": KEY, "name": "Acceptance", "color": "#22c55e"}
    )
    expect(status, 201, "create project")
    assert body["key"] == KEY and body.get("public_id"), body
    STATE["project_id"] = body["public_id"]
    for ident in (KEY, body["public_id"]):
        status, got = api.call("GET", f"/api/projects/{ident}")
        expect(status, 200, f"get project {ident}")
        assert got["name"] == "Acceptance"


@check("project_validation")
def _project_validation() -> None:
    expect(
        api.call("POST", "/api/projects", {"key": KEY, "name": "dup"})[0],
        409,
        "duplicate key",
    )
    expect(
        api.call("POST", "/api/projects", {"key": "a1", "name": "bad"})[0],
        422,
        "bad key",
    )
    expect(
        api.call("POST", "/api/projects", {"key": "ZZZ", "name": ""})[0],
        422,
        "empty name",
    )
    expect(api.call("GET", "/api/projects/NOPE")[0], 404, "unknown project")


@check("task_create_fields_and_defaults")
def _task_create() -> None:
    first = make_task(
        title="First task", priority=2, due_date="2020-01-01", labels=["gpu", "nas"]
    )
    assert first["ref"] == f"{KEY}-1" and first["number"] == 1, first
    assert (
        first["status"] == "inbox"
        and first["priority"] == 2
        and first["due_date"] == "2020-01-01"
    ), first
    assert sorted(first["labels"]) == ["gpu", "nas"], first
    for key in (
        "public_id",
        "project_key",
        "position",
        "source",
        "created_at",
        "updated_at",
        "completed_at",
    ):
        assert key in first, f"missing field {key}"
    second = make_task(title="Second task")
    assert (
        second["ref"] == f"{KEY}-2"
        and second["priority"] == 3
        and second["status"] == "inbox"
    ), second
    STATE["first"] = first["public_id"]


@check("task_validation_422")
def _task_validation() -> None:
    url = f"/api/projects/{KEY}/tasks"
    bad = [
        {"title": "ok title", "priority": 9},
        {"title": ""},
        {"title": "ab"},
        {"title": "ok title", "status": "nope"},
        {"title": "ok title", "labels": [f"l{i}" for i in range(9)]},
        {"title": "ok title", "due_date": "2020-13-45"},
    ]
    for body in bad:
        status, _ = api.call("POST", url, body)
        assert status == 422, f"{body} -> HTTP {status}, wanted 422"


@check("task_get_by_ref_patch")
def _task_patch() -> None:
    assert task(f"{KEY}-1")["title"] == "First task"
    status, body = api.call(
        "PATCH", f"/api/tasks/{KEY}-1", {"priority": 1, "title": "First task!"}
    )
    expect(status, 200, "patch task")
    assert body["priority"] == 1 and body["title"] == "First task!", body
    expect(
        api.call("PATCH", f"/api/tasks/{KEY}-1", {"priority": 0})[0],
        422,
        "patch bad priority",
    )
    expect(api.call("GET", f"/api/tasks/{KEY}-999")[0], 404, "unknown task")


@check("task_move_and_completed_at")
def _task_move() -> None:
    status, moved = api.call(
        "POST", f"/api/tasks/{KEY}-1/move", {"status": "doing", "position": 0}
    )
    expect(status, 200, "move to doing")
    assert moved["status"] == "doing" and moved["completed_at"] is None, moved
    status, done = api.call(
        "POST", f"/api/tasks/{KEY}-1/move", {"status": "done", "position": 0}
    )
    expect(status, 200, "move to done")
    assert done["completed_at"], "completed_at not set when moved to done"
    status, back = api.call(
        "POST", f"/api/tasks/{KEY}-1/move", {"status": "todo", "position": 0}
    )
    assert back["completed_at"] is None, "completed_at not cleared"
    expect(
        api.call("POST", f"/api/tasks/{KEY}-1/move", {"status": "nope", "position": 0})[
            0
        ],
        422,
        "move bad status",
    )


@check("task_list_filters_and_sort")
def _filters() -> None:
    make_task(title="Alpha gpu job", priority=1, labels=["gpu"], status="doing")
    make_task(
        title="Beta nas cleanup",
        priority=4,
        labels=["nas"],
        due_date="2030-01-01",
        status="todo",
    )
    base = f"/api/projects/{KEY}/tasks"

    def titles(query: str) -> list[str]:
        status, body = api.call("GET", base + query)
        expect(status, 200, f"list {query}")
        return [t["title"] for t in body["items"]]

    assert all("gpu" in t.lower() for t in titles("?label=gpu")), "label filter"
    assert titles("?status=doing") and all(
        t["status"] == "doing"
        for t in api.call("GET", base + "?status=doing")[1]["items"]
    ), "status filter"
    assert any("Alpha" in t for t in titles("?q=ALPHA")), (
        "q filter must be case-insensitive"
    )
    assert all(
        t["priority"] == 1 for t in api.call("GET", base + "?priority=1")[1]["items"]
    ), "priority filter"
    over = api.call("GET", base + "?overdue=true")[1]["items"]
    assert over and all(t["due_date"] and t["due_date"] < "2026-12-31" for t in over), (
        "overdue filter"
    )
    prios = [
        t["priority"]
        for t in api.call("GET", base + "?sort=priority&limit=100")[1]["items"]
    ]
    assert prios == sorted(prios), f"sort=priority not ordered: {prios}"
    expect(api.call("GET", base + "?status=nope")[0], 422, "bad status filter")
    expect(api.call("GET", base + "?limit=0")[0], 422, "limit 0")


@check("cursor_paging_no_gaps_or_duplicates")
def _paging() -> None:
    for i in range(7):
        make_task(title=f"Paging task {i}")
    seen: list[str] = []
    cursor = None
    for _ in range(50):
        path = f"/api/projects/{KEY}/tasks?limit=3" + (
            f"&cursor={cursor}" if cursor else ""
        )
        status, body = api.call("GET", path)
        expect(status, 200, "page")
        assert len(body["items"]) <= 3, "page larger than limit"
        seen += [t["public_id"] for t in body["items"]]
        cursor = body["next_cursor"]
        if not cursor:
            break
    total = api.call("GET", f"/api/projects/{KEY}/summary")[1]["total"]
    assert len(seen) == len(set(seen)), "duplicate items across pages"
    assert len(seen) == total, f"paged {len(seen)} items but summary total is {total}"


@check("summary_counts")
def _summary() -> None:
    status, body = api.call("GET", f"/api/projects/{KEY}/summary")
    expect(status, 200, "summary")
    assert set(body["counts"]) == {"inbox", "todo", "doing", "done"}, body
    assert sum(body["counts"].values()) == body["total"] and body["overdue"] >= 1, body


@check("comments")
def _comments() -> None:
    status, made = api.call(
        "POST", f"/api/tasks/{KEY}-1/comments", {"body": "Looks **good**"}
    )
    expect(status, 201, "create comment")
    status, body = api.call("GET", f"/api/tasks/{KEY}-1/comments")
    assert any(c["public_id"] == made["public_id"] for c in body["items"]), (
        "comment not listed"
    )
    expect(
        api.call("POST", f"/api/tasks/{KEY}-1/comments", {"body": ""})[0],
        422,
        "empty comment",
    )
    expect(
        api.call("DELETE", f"/api/comments/{made['public_id']}")[0],
        204,
        "delete comment",
    )
    expect(
        api.call("POST", f"/api/tasks/{KEY}-999/comments", {"body": "x"})[0],
        404,
        "comment on missing task",
    )


@check("notes")
def _notes() -> None:
    status, note = api.call(
        "POST", f"/api/projects/{KEY}/notes", {"title": "Plan", "body": "# Plan"}
    )
    expect(status, 201, "create note")
    expect(
        api.call("PATCH", f"/api/notes/{note['public_id']}", {"body": "# Plan 2"})[0],
        200,
        "patch note",
    )
    assert api.call("GET", f"/api/projects/{KEY}/notes")[1]["items"], "notes not listed"
    expect(
        api.call("POST", f"/api/projects/{KEY}/notes", {"title": "", "body": "x"})[0],
        422,
        "empty note title",
    )
    expect(api.call("DELETE", f"/api/notes/{note['public_id']}")[0], 204, "delete note")


@check("activity_written")
def _activity() -> None:
    kinds = {
        a["kind"] for a in api.call("GET", f"/api/tasks/{KEY}-1/activity")[1]["items"]
    }
    assert {"task_created", "status_changed"} <= kinds, f"task activity kinds {kinds}"
    pkinds = {
        a["kind"] for a in api.call("GET", f"/api/projects/{KEY}/activity")[1]["items"]
    }
    assert "comment_added" in pkinds, f"project activity kinds {pkinds}"


@check("search_and_labels")
def _search() -> None:
    status, body = api.call("GET", "/api/search?q=alpha")
    expect(status, 200, "search")
    assert any(i.get("ref") and i.get("project_key") == KEY for i in body["items"]), (
        body
    )
    expect(api.call("GET", "/api/search?q=")[0], 422, "empty search")
    labels = {
        item["label"]: item["count"] for item in api.call("GET", "/api/labels")[1]
    }
    assert labels.get("gpu", 0) >= 1, labels


@check("dashboard")
def _dashboard() -> None:
    status, body = api.call("GET", "/api/dashboard")
    expect(status, 200, "dashboard")
    mine = [p for p in body["projects"] if p["key"] == KEY]
    assert mine and "counts" in mine[0] and "overdue" in mine[0], body["projects"]
    assert (
        isinstance(body["recent_activity"], list) and len(body["recent_activity"]) <= 10
    )


@check("intake")
def _intake() -> None:
    good = {
        "requester": "David",
        "email": "d@example.com",
        "title": "Add dark mode",
        "priority": 2,
        "project_key": KEY,
    }
    status, body = api.call("POST", "/api/intake", good)
    expect(status, 201, "intake")
    assert (
        body["status"] == "inbox"
        and body["source"] == "intake"
        and body["requester"] == "David"
    ), body
    expect(
        api.call("POST", "/api/intake", {**good, "priority": 9})[0],
        422,
        "intake priority",
    )
    expect(
        api.call("POST", "/api/intake", {**good, "email": "nope"})[0],
        422,
        "intake email",
    )
    expect(
        api.call("POST", "/api/intake", {**good, "project_key": "NOPE"})[0],
        404,
        "intake unknown project",
    )


UI_CHECKS: list[tuple[str, str, list[str]]] = [
    (
        "ui_dashboard_elements",
        "/",
        ["project-card", "search-input", "theme-toggle", "new-project"],
    ),
    (
        "ui_board_elements",
        f"/projects/{KEY}",
        [
            "column-inbox",
            "column-todo",
            "column-doing",
            "column-done",
            "task-card",
            "filter-q",
            "view-toggle",
        ],
    ),
    ("ui_intake_elements", "/intake", ["intake-form", "intake-submit"]),
]


def chromium(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, capture_output=True, text=True, timeout=120, check=False
    )


def colour_stats(png: Path) -> tuple[int, float]:
    img = Image.open(png).convert("RGB").resize((320, 225))
    px = list(img.getdata())
    distinct = len({(r >> 4, g >> 4, b >> 4) for r, g, b in px})
    coloured = sum(1 for r, g, b in px if max(r, g, b) - min(r, g, b) > 40) / len(px)
    return distinct, coloured


def add_ui_checks(frontend: str, out_dir: Path, shot: Path, dump: Path) -> None:
    for name, path, ids in UI_CHECKS:

        def dom_check(path: str = path, ids: list[str] = ids) -> None:
            proc = chromium(str(dump), frontend.rstrip("/") + path)
            dom = proc.stdout
            assert "Welcome to nginx" not in dom, "the page is the stock nginx page"
            missing = [i for i in ids if f'data-testid="{i}"' not in dom]
            assert not missing, f"missing data-testid: {missing}"

        CHECKS.append((name, dom_check))
    for name, path in (
        ("ui_colour_dashboard", "/"),
        ("ui_colour_board", f"/projects/{KEY}"),
    ):

        def colour_check(name: str = name, path: str = path) -> None:
            png = out_dir / f"{name}.png"
            chromium(str(shot), frontend.rstrip("/") + path, str(png))
            assert png.exists(), "no screenshot"
            distinct, coloured = colour_stats(png)
            assert distinct >= 40 and coloured >= 0.01, (
                f"looks unstyled: {distinct} distinct colours, {coloured:.1%} coloured pixels"
            )

        CHECKS.append((name, colour_check))


@check("seed_idempotent_and_cascade_delete")
def _cascade() -> None:
    expect(api.call("DELETE", f"/api/projects/{KEY}")[0], 204, "delete project")
    expect(api.call("GET", f"/api/projects/{KEY}")[0], 404, "project gone")
    expect(
        api.call("GET", f"/api/tasks/{STATE['first']}")[0],
        404,
        "tasks deleted with the project",
    )


def seed_checks(compose_dir: Path) -> None:
    def seed() -> None:
        counts = []
        for _ in range(2):
            proc = subprocess.run(
                [
                    "docker",
                    "compose",
                    "exec",
                    "-T",
                    "backend",
                    "python",
                    "-m",
                    "app.seed_homelab",
                ],
                cwd=compose_dir,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            assert proc.returncode == 0, f"seed command failed: {proc.stderr[-300:]}"
            counts.append(len(api.call("GET", "/api/projects?limit=100")[1]["items"]))
        assert counts[0] >= 3, f"seed created {counts[0]} projects, wanted 3"
        assert counts[0] == counts[1], f"seed is not idempotent: {counts}"

    CHECKS.insert(0, ("seed_command", seed))


def main() -> None:
    global api
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", required=True)
    parser.add_argument("--frontend")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--compose-dir", type=Path)
    parser.add_argument(
        "--screenshot",
        type=Path,
        default=Path(__file__).with_name("page_screenshot.sh"),
    )
    args = parser.parse_args()
    api = Api(args.api)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.compose_dir:
        seed_checks(args.compose_dir)
    if args.frontend:
        chrome = max(
            Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome")
        )
        dump = args.out_dir / "dump_dom.sh"
        dump.write_text(
            f'#!/bin/bash\ntimeout 90 "{chrome}" --headless=new --no-sandbox --disable-gpu --virtual-time-budget=8000 --dump-dom "$1" 2>/dev/null\n'
        )
        dump.chmod(0o755)
        # UI checks run before the cascade-delete check removes the acceptance project
        cascade = CHECKS.pop()
        add_ui_checks(args.frontend, args.out_dir, args.screenshot, dump)
        CHECKS.append(cascade)
    for name, fn in CHECKS:
        try:
            fn()
            RESULTS.append({"name": name, "ok": True, "detail": ""})
        except (
            AssertionError,
            KeyError,
            TypeError,
            IndexError,
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            RESULTS.append(
                {
                    "name": name,
                    "ok": False,
                    "detail": f"{type(exc).__name__}: {exc}"[:300],
                }
            )
    passed = sum(r["ok"] for r in RESULTS)
    for r in RESULTS:
        print(
            ("PASS " if r["ok"] else "FAIL ")
            + r["name"]
            + ("" if r["ok"] else f"  ({r['detail']})")
        )
    print(f"ACCEPTANCE {passed}/{len(RESULTS)}")
    (args.out_dir / "acceptance.json").write_text(
        json.dumps(
            {"passed": passed, "total": len(RESULTS), "results": RESULTS}, indent=2
        )
    )


if __name__ == "__main__":
    main()
