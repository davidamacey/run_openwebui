#!/usr/bin/env python3
"""Write docs/bakeoff_report.md: the full comparison of the LabBoard v2 agent builds.

    python3 -I scripts/bakeoff_report.py

Reads every docs/agent_runs/labboard2-*/ folder (report.json, opencode_stats.json, gates.txt, acceptance/,
settings.json, nudges.txt, status.txt) and writes one readable document: the task, the hardware, the settings
of each run, the results, what each model built, and the prompt. Re-run it after every build.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "docs/agent_runs"
OUT = ROOT / "docs/bakeoff_report.md"

# Model capability tests (docs/test_results/, docs/glimmer_inkling_notes.md): one A6000, vLLM, killboy vehicle-crop labeling.
CAPABILITY = [
    ("Glimmer 1.5 INT4 (GPTQ) + drafter", "121", "35/40 (88%)", "6.3-8.6", "13/13"),
    ("Gemma 4 31B QAT INT4", "31.5", "33/40 (82%)", "1.5", "13/13"),
    ("Qwen3.8-27B FP8", "22.6", "20/40 (50%)", "0.84", "13/13"),
    ("Gemma 4 12B QAT INT4", "67.3", "28/40 (70%)", "1.25", "13/13"),
]


def load(path: Path) -> dict:
    """Read a JSON file, or return an empty dict when it is missing or broken."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def read(path: Path) -> str:
    """Read a text file, or return an empty string."""
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def label(run: Path) -> str:
    """Run folder name without the timestamp."""
    name = re.sub(r"-\d{8}-\d{4}", "", run.name.removeprefix("labboard2-"))
    notes = {
        "gemma31b": "gemma31b (thinking OFF, dead end: stopped early by a runner bug)",
        "glimmer": "glimmer (effort high)",
    }
    return notes.get(name, name)


def gates(run: Path) -> tuple[int, int, list[str]]:
    """Return (passed, total, failed names) for the independent gates, acceptance excluded."""
    passed = total = 0
    failed: list[str] = []
    for line in read(run / "gates.txt").splitlines():
        parts = line.split()
        if (
            len(parts) < 3
            or parts[0] != "GATE"
            or parts[1] in {"acceptance", "fresh_clone"}
        ):
            continue
        if parts[2] in {"pass", "fail"}:
            total += 1
            if parts[2] == "pass":
                passed += 1
            else:
                failed.append(parts[1])
    return passed, total, failed


def fmt_int(value: object) -> str:
    """Thousands separators for numbers, a dash for missing values."""
    return (
        f"{value:,}" if isinstance(value, (int, float)) and value is not None else "-"
    )


def run_rows(runs: list[Path]) -> tuple[list[str], list[str]]:
    """Build the settings table and the results table."""
    settings_rows = [
        "| Run | Model (OpenCode id) | Engine / image | vLLM | GPU | Context | Reasoning | Sampling (request body) | Seqs / chunk |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    result_rows = [
        "| Run | Status | Wall time | Nudges | Prompt tokens | Output tokens | Reasoning tokens | Requests | Commits | Lines added | Files rewritten | Tests | Tool calls (failed) | Gates | Acceptance |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for run in runs:
        settings = load(run / "settings.json")
        report = load(run / "report.json")
        stats = load(run / "opencode_stats.json")
        git = report.get("git", {})
        oc = settings.get("opencode", {})
        command = settings.get("vllm_command") or []
        flags = " ".join(command) if isinstance(command, list) else str(command)
        seqs = re.search(r"--max-num-seqs (\S+)", flags)
        chunk = re.search(r"--max-num-batched-tokens (\S+)", flags)
        body = oc.get("request_body") or {}
        sampling = ", ".join(
            f"{k}={v}" for k, v in body.items() if k != "chat_template_kwargs"
        )
        if "chat_template_kwargs" in body:
            sampling += ", thinking=on"
        reasoning = oc.get("reasoningEffort") or (
            "thinking on (template)" if "qwen" in label(run) else "-"
        )
        settings_rows.append(
            f"| {label(run)} | {settings.get('model_id', '-')} | {settings.get('image', '-')} | "
            f"{(settings.get('vllm_version') or '-')[:14]} | GPU {settings.get('gpu_env', '0')} (A6000 48 GB) | "
            f"{fmt_int(oc.get('context_limit'))} | {reasoning} | {sampling or '-'} | "
            f"{seqs.group(1) if seqs else '-'} / {chunk.group(1) if chunk else '-'} |"
        )
        passed, total, _ = gates(run)
        acc = load(run / "acceptance/acceptance.json")
        acc_text = f"{acc.get('passed')}/{acc.get('total')}" if acc else "-"
        tokens = stats.get("tokens", {})
        tools = stats.get("tools", {}).get("totals", {})
        wall = report.get("wall_seconds")
        result_rows.append(
            f"| {label(run)} | {read(run / 'status.txt') or 'running'} | {f'{wall / 60:.0f} min' if wall else '-'} | "
            f"{read(run / 'nudges.txt') or '0'} | {fmt_int(report.get('prompt_tokens'))} | "
            f"{fmt_int(report.get('generation_tokens'))} | {fmt_int(tokens.get('reasoning'))} | "
            f"{fmt_int(report.get('requests'))} | {git.get('commits', '-')} | {fmt_int(git.get('lines_added'))} | "
            f"{git.get('files_rewritten', '-')} | {git.get('test_files', '-')} | "
            f"{tools.get('calls', '-')} ({tools.get('failed', '-')}) | "
            f"{f'{passed}/{total}' if total else '-'} | {acc_text} |"
        )
    return settings_rows, result_rows


def summary_rows(runs: list[Path]) -> list[str]:
    """Compact one-line-per-run table for the top of the report."""
    rows = [
        "| Run | Finished? | Time | Output tokens | Prompt tokens | Nudges | Tool calls (failed) | Gates | Acceptance | Tour |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for run in runs:
        report = load(run / "report.json")
        stats = load(run / "opencode_stats.json")
        tools = stats.get("tools", {}).get("totals", {})
        passed, total, _ = gates(run)
        acc = load(run / "acceptance/acceptance.json")
        tour = load(run / "tour/tour.json")
        wall = report.get("wall_seconds")
        rows.append(
            f"| {label(run)} | {read(run / 'status.txt') or 'running'} | {f'{wall / 60:.0f} min' if wall else '-'} | "
            f"{fmt_int(report.get('generation_tokens'))} | {fmt_int(report.get('prompt_tokens'))} | {read(run / 'nudges.txt') or '0'} | "
            f"{tools.get('calls', '-')} ({tools.get('failed', '-')}) | {f'{passed}/{total}' if total else '-'} | "
            f"{(str(acc.get('passed')) + '/' + str(acc.get('total'))) if acc else '-'} | "
            f"{(str(tour.get('steps_ok')) + '/' + str(tour.get('steps_total'))) if tour else '-'} |"
        )
    return rows


def run_detail(run: Path) -> list[str]:
    """One section per run: what was built, what failed, where the files are."""
    report = load(run / "report.json")
    git = report.get("git", {})
    settings = load(run / "settings.json")
    _, _, failed = gates(run)
    acc = load(run / "acceptance/acceptance.json")
    failed_acc = [
        r for r in acc.get("results", []) if not r.get("ok", r.get("passed", True))
    ]
    lines = [f"### {label(run)}", ""]
    lines.append(
        f"- Run folder: `{run.relative_to(ROOT)}` (events, run log, gates, metrics, screenshots, settings, prompt)"
    )
    lines.append(
        f"- Repository with the code: `{settings.get('repo', '-')}` (tag `base` is the empty start; `git log` shows every step)"
    )
    if git.get("commit_subjects"):
        lines.append(
            "- Commits: " + "; ".join(f"`{s}`" for s in git["commit_subjects"])
        )
    if git.get("most_rewritten"):
        lines.append(
            "- Most rewritten files: "
            + ", ".join(f"`{name}` x{count}" for name, count in git["most_rewritten"])
        )
    lines.append(f"- Failed gates: {', '.join(failed) if failed else 'none'}")
    if failed_acc:
        lines.append(
            "- Failed acceptance checks: "
            + ", ".join(f"`{r.get('name')}`" for r in failed_acc)
        )
    tour_gif = run / "tour/tour.gif"
    if tour_gif.exists():
        lines.append(
            f"- Walkthrough (dashboard, board, task, notes, intake, dark mode, phone): `{tour_gif.relative_to(ROOT)}`"
        )
        lines.append(
            f"  ![walkthrough of {label(run)}]({tour_gif.relative_to(ROOT / 'docs')})"
        )
    for shot in sorted((run / "acceptance").glob("*.png")):
        lines.append(f"- Screenshot `{shot.relative_to(ROOT)}`")
        lines.append(f"  ![{shot.stem}]({shot.relative_to(ROOT / 'docs')})")
    lines.append("")
    return lines


def main() -> int:
    """Assemble the report."""
    runs = sorted(
        p for p in RUNS.glob("labboard2-*") if p.is_dir() and (p / "run.log").exists()
    )
    settings_rows, result_rows = run_rows(runs)
    out = [
        "# Local coding-agent bake-off: LabBoard v2",
        "",
        "Generated by `scripts/bakeoff_report.py` from the run folders in `docs/agent_runs/`. Do not edit by hand.",
        "",
        "> **Status 2026-12-20:** paused by the owner. Glimmer 1.5 INT4 completed the build in 46 minutes and is the reference; Gemma 4 31B was too slow and was stopped; the Qwen runs and Glimmer at xhigh are prepared but not run. See `docs/BAKEOFF.md` (Status).",
        "",
        "## At a glance",
        "",
        "Time to complete, tokens and effort for every build. The same prompt and spec were given to each model.",
        "",
        *summary_rows(runs),
        "",
        "## The task",
        "",
        (
            "Each model, driven by OpenCode with no human help, builds **LabBoard**: a homelab project and task board (Svelte frontend, "
            "FastAPI backend, Postgres, Docker compose, reachable from the LAN). The full product spec is `docs/design/labboard2_SPEC.md` "
            "(domain, database rules, exact API contract, pages with test ids, colour tokens, containers). The agent instructions are "
            "`docs/design/labboard2_AGENTS.md`; the engineering standards the agent must follow are copied from `~/.claude/rules`. "
            "The prompt (8 steps: plan, database, API, containers, frontend, intake, UI verification with screenshots, README and progress log) is at the end of this file."
        ),
        "",
        "## Hardware and software",
        "",
        (
            "- Host: superserver. GPUs: RTX A6000 48 GB (slots 0 and 2), RTX 3080 Ti 12 GB (slot 1); no NVLink. Every build runs on **GPU 0 only**, one build at a time; "
            "OpenTranscribe has priority and a build stops itself on relay mail or when GPU 0 is taken."
        ),
        "- Models are served by vLLM in Docker (images and versions in the settings table), weights read-only from `/mnt/nas/ai/models/`. The agent runs at idle CPU/IO priority.",
        "- Agent: OpenCode 2.x (`opencode run --standalone --auto`), local providers only, shared config `opencode/opencode.jsonc` (copied into each repo; the copy used is saved in each run folder).",
        "- Rule: every model gets the strongest reasoning it offers (Glimmer `xhigh`; Qwen and Gemma thinking on, they have no levels). The OpenCode context limit equals the server `max-model-len`.",
        "",
        "## Settings per run",
        "",
        *settings_rows,
        "",
        "## Results per run",
        "",
        (
            "Gates run on a **fresh clone** of the agent's repo, never on the agent's own working copy: compose up, health, OpenAPI, frontend serves the real app, "
            "ruff, ruff format, mypy, pytest, `npm run check`, `npm run build`. Acceptance is 23 independent checks (API contract, DOM test ids in headless Chromium, colour test on screenshots, seed idempotence)."
        ),
        "Nudges: how many times the runner had to tell the agent to continue after it ended its turn early.",
        "",
        *result_rows,
        "",
        "## Model capability (separate tests, same hardware)",
        "",
        "One A6000, vLLM, image labeling of vehicle crops (40 images) and a 13-check chat suite. Sources: `docs/test_results/RESULTS.md`, `docs/glimmer_inkling_notes.md`.",
        "",
        "| Model | Single-stream tok/s | Labeling | Best crops/s | Chat |",
        "|---|---|---|---|---|",
        *[
            f"| {name} | {tps} | {lab} | {cps} | {chat} |"
            for name, tps, lab, cps, chat in CAPABILITY
        ],
        "",
        "## What each run built",
        "",
    ]
    for run in runs:
        out.extend(run_detail(run))
    out += [
        "## Where everything is stored",
        "",
        "- Weights and model cards: `/mnt/nas/ai/models/<family>/` (index in `README.md` there).",
        "- Compose layers: `docker-compose.<layer>.yaml` in this repo (`scripts/stack.sh <layer> up -d <service>`).",
        "- Code each model wrote: `/mnt/nvm/repos/labboard2-<tag>/` (own git history).",
        "- Raw run data: `docs/agent_runs/labboard2-<tag>-<stamp>/` (`events.jsonl` every tool call (local only, not committed), `report.json`, `opencode_stats.json`, `gates.txt`, `acceptance/`, `settings.json`, `prompt.txt`, `opencode.jsonc`).",
        "- Serving and agent configuration notes: `docs/serving_for_coding_agents.md`; model tests: `docs/glimmer_inkling_notes.md`.",
        "- Re-run the queue: `scripts/run_bakeoff_queue.sh`; rebuild this report: `python3 -I scripts/bakeoff_report.py`.",
        "",
        "## The prompt",
        "",
        "```text",
        read(ROOT / "docs/design/labboard2_oneshot_prompt.txt"),
        "```",
        "",
    ]
    OUT.write_text("\n".join(out))
    print(f"wrote {OUT.relative_to(ROOT)} with {len(runs)} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
