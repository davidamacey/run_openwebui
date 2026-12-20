"""Measure one unattended coding-agent build: tokens (from the vLLM server), wall time, and git churn.

  agent_run_metrics.py snapshot --port 8018 --out before.json
  agent_run_metrics.py report --repo /mnt/nvm/repos/labboard-glimmer --before before.json --after after.json \
      --base base --out report.json

Tokens come from the server's own Prometheus counters, so they are the same for every agent harness. Churn comes from git:
lines added and deleted over all commits after the base tag, how much of what was written survived into the final tree,
and how many files were rewritten in more than one commit.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

COUNTERS = (
    "vllm:prompt_tokens_total",
    "vllm:generation_tokens_total",
    "vllm:request_success_total",
)
TEXT_SUFFIXES = {
    ".py",
    ".ts",
    ".js",
    ".svelte",
    ".css",
    ".html",
    ".sql",
    ".yml",
    ".yaml",
    ".toml",
    ".md",
    ".json",
    ".sh",
    ".mako",
    ".ini",
    ".txt",
}


def server_counters(port: int) -> dict[str, float]:
    try:
        text = (
            urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=10)
            .read()
            .decode()
        )
    except OSError:
        return {}
    totals: dict[str, float] = {}
    for line in text.splitlines():
        match = re.match(r"(vllm:[a-z_]+_total)\{[^}]*\}\s+([0-9.eE+-]+)", line)
        if match and match.group(1) in COUNTERS:
            totals[match.group(1)] = totals.get(match.group(1), 0.0) + float(
                match.group(2)
            )
    return totals


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    ).stdout


def churn(repo: Path, base: str) -> dict[str, Any]:
    log = git(
        repo, "log", f"{base}..HEAD", "--reverse", "--numstat", "--format=@@%H|%ct|%s"
    )
    commits = 0
    added = deleted = 0
    touched: collections.Counter[str] = collections.Counter()
    first_ts = last_ts = None
    subjects = []
    for line in log.splitlines():
        if line.startswith("@@"):
            _, ts, subject = line[2:].split("|", 2)
            commits += 1
            first_ts = first_ts or int(ts)
            last_ts = int(ts)
            subjects.append(subject)
        elif line.strip():
            a, d, path = line.split("\t", 2)
            if a != "-":
                added += int(a)
                deleted += int(d)
            touched[path] += 1
    final_lines = 0
    for path in git(repo, "ls-files").splitlines():
        p = repo / path
        if p.suffix in TEXT_SUFFIXES and p.is_file() and p.stat().st_size < 2_000_000:
            final_lines += sum(1 for _ in p.open(errors="ignore"))
    tests = sum(
        1
        for path in git(repo, "ls-files").splitlines()
        if re.search(r"(^|/)(test_[^/]*\.py|[^/]*\.(test|spec)\.[jt]s)$", path)
    )
    return {
        "commits": commits,
        "lines_added": added,
        "lines_deleted": deleted,
        "churn_ratio": round(deleted / added, 3) if added else None,
        "final_lines": final_lines,
        "survival": round(final_lines / added, 3) if added else None,
        "files_touched": len(touched),
        "files_rewritten": sum(1 for n in touched.values() if n > 1),
        "most_rewritten": touched.most_common(5),
        "test_files": tests,
        "first_commit_ts": first_ts,
        "last_commit_ts": last_ts,
        "commit_subjects": subjects[:60],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("--port", type=int, required=True)
    snap.add_argument("--out", type=Path, required=True)
    rep = sub.add_parser("report")
    rep.add_argument("--repo", type=Path, required=True)
    rep.add_argument("--before", type=Path, required=True)
    rep.add_argument("--after", type=Path, required=True)
    rep.add_argument("--base", default="base")
    rep.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.cmd == "snapshot":
        args.out.write_text(
            json.dumps({"time": time.time(), "counters": server_counters(args.port)})
        )
        return
    before = json.loads(args.before.read_text())
    after = json.loads(args.after.read_text())
    delta = {
        k: after["counters"].get(k, 0.0) - before["counters"].get(k, 0.0)
        for k in COUNTERS
    }
    seconds = after["time"] - before["time"]
    report = {
        "wall_seconds": round(seconds),
        "prompt_tokens": int(delta["vllm:prompt_tokens_total"]),
        "generation_tokens": int(delta["vllm:generation_tokens_total"]),
        "requests": int(delta["vllm:request_success_total"]),
        "generation_tokens_per_second": round(
            delta["vllm:generation_tokens_total"] / seconds, 1
        )
        if seconds
        else None,
        "git": churn(args.repo, args.base),
    }
    args.out.write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "git"}, indent=1))
    print(
        {
            k: v
            for k, v in report["git"].items()
            if k not in ("commit_subjects", "most_rewritten")
        }
    )


if __name__ == "__main__":
    main()
