"""Turn the saved test results in docs/test_results/ into markdown comparison tables.

    python3 -B scripts/summarize_results.py [results_dir]

Reads every *.json written by model_eval.py (and the matching .log for start-up time and KV cache
size) and prints: an overview table, the image-labeling throughput table, and the unscored answers.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def log_facts(log: Path) -> dict[str, str]:
    text = log.read_text(errors="replace") if log.exists() else ""
    healthy = re.search(r"healthy after (\d+)s", text)
    kv = re.search(r"GPU KV cache size: ([\d,]+) tokens", text)
    return {
        "start": f"{healthy.group(1)} s" if healthy else "?",
        "kv": kv.group(1) if kv else "n/a",
    }


def group(results: dict, name: str) -> dict:
    value = results.get(name, {})
    return {} if "error" in value else value


def fmt_pass(value: dict | None) -> str:
    if not value:
        return "n/a"
    return "pass" if value.get("passed") else "FAIL"


def overview(rows: list[tuple[str, dict, dict]]) -> str:
    lines = [
        "| Stage | Data | Start | KV tokens | Chat | 1-stream tok/s | Batch 1/4/8 tok/s | Chart | Shapes | COCO recall | Killboy exact (4/req, sequential) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for stage, results, facts in rows:
        chat = group(results, "chat").get("summary", {})
        batch = group(results, "batch")
        vision = group(results, "vision")
        killboy = group(results, "killboy")
        coco = vision.get("coco_presence", {}).get("mean_recall_of_large_objects")
        batch_text = (
            "/".join(
                f"{batch[w]['aggregate_tokens_per_second']:.0f}"
                for w in ("1", "4", "8")
            )
            if batch
            else "n/a"
        )
        chat_text = f"{chat['passed']}/{chat['scored']}" if chat else "n/a"
        kill_text = (
            f"{killboy['exact_correct']}/{killboy['crops']} ({killboy['exact_accuracy']:.0%})"
            if killboy
            else "n/a"
        )
        lines.append(
            f"| {stage} | {results.get('data_version', 'v1-padded')} | {facts['start']} | {facts['kv']} | {chat_text} | "
            f"{chat.get('single_stream_tokens_per_second', 'n/a')} | {batch_text} | "
            f"{fmt_pass(vision.get('chart'))} | {fmt_pass(vision.get('shapes'))} | "
            f"{coco if coco is not None else 'n/a'} | {kill_text} |"
        )
    return "\n".join(lines)


def throughput(rows: list[tuple[str, dict, dict]]) -> str:
    configs: list[str] = []
    for _stage, results, _facts in rows:
        for key in group(results, "tput"):
            if key not in configs:
                configs.append(key)
    header = "| Stage | " + " | ".join(configs) + " |"
    lines = [header, "|---|" + "---|" * len(configs)]
    for stage, results, _facts in rows:
        tput = group(results, "tput")
        cells = []
        for key in configs:
            cell = tput.get(key)
            cells.append(
                f"{cell['crops_per_second']} /s ({cell['exact_accuracy']:.0%})"
                if cell
                else "n/a"
            )
        lines.append(f"| {stage} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def imgfmt_table(rows: list[tuple[str, dict, dict]]) -> str:
    configs: list[str] = []
    for _stage, results, _facts in rows:
        for key in group(results, "imgfmt"):
            if key not in configs:
                configs.append(key)
    lines = ["| Stage | " + " | ".join(configs) + " |", "|---|" + "---|" * len(configs)]
    for stage, results, _facts in rows:
        data = group(results, "imgfmt")
        if not data:
            continue
        cells = []
        for key in configs:
            cell = data.get(key)
            if not cell or "error" in cell:
                cells.append("error" if cell else "n/a")
            else:
                macro = (
                    f" (macro {cell['macro_accuracy']:.0%})"
                    if "macro_accuracy" in cell
                    else ""
                )
                cells.append(
                    f"{cell['exact_accuracy']:.0%}{macro}, {cell['prompt_tokens_per_crop']} tok/crop, "
                    f"{cell['crops_per_second']}/s"
                )
        lines.append(f"| {stage} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def cluster_table(rows: list[tuple[str, dict, dict]]) -> str:
    lines = [
        "| Stage | Mode | Clusters | Correct | Crops covered per s | Prompt tok/cluster | Completion tok/cluster |",
        "|---|---|---|---|---|---|---|",
    ]
    for stage, results, _facts in rows:
        for mode, cell in group(results, "cluster").items():
            if "error" in cell:
                lines.append(f"| {stage} | {mode} | error | | | | |")
                continue
            lines.append(
                f"| {stage} | {mode} | {cell['clusters']} | {cell['correct']} ({cell['accuracy']:.0%}) | "
                f"{cell['crops_covered_per_second']} | {cell['prompt_tokens_per_cluster']} | "
                f"{cell['completion_tokens_per_cluster']} |"
            )
    return "\n".join(lines)


def originals_table(rows: list[tuple[str, dict, dict]]) -> str:
    lines = [
        "| Stage | Size sent | Photos | Errors | Mean s | Mean prompt tokens | Mean MB | Agrees with original |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for stage, results, _facts in rows:
        for label, cell in group(results, "originals").items():
            lines.append(
                f"| {stage} | {label} | {cell['photos']} | {cell['errors']} | {cell['mean_seconds']} | "
                f"{cell['mean_prompt_tokens']} | {cell['mean_megabytes']} | "
                f"{cell['agrees_with_original']}/{cell['photos'] - cell['errors']} |"
            )
    return "\n".join(lines)


def catalog_table(rows: list[tuple[str, dict, dict]]) -> str:
    lines = [
        "| Stage | Class list | Crops | Exact | Balanced (macro) | Cruiserbike recall | Prompt tok/crop | Top confusions (truth -> model: count) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for stage, results, _facts in rows:
        for style, cell in group(results, "catalog").items():
            cruiser = cell["by_class"].get("cruiserbike")
            recall = f"{cruiser[0]}/{cruiser[1]}" if cruiser else "n/a"
            confusions = "; ".join(
                f"{c['truth']}->{c['model']}: {c['count']}"
                for c in cell["top_confusions"][:3]
            )
            label = "pipeline flat list" if style == "pipeline" else "described catalog"
            lines.append(
                f"| {stage} | {label} | {cell['crops']} | {cell['exact_accuracy']:.0%} | {cell['macro_accuracy']:.0%} | "
                f"{recall} | {cell['prompt_tokens_per_crop']} | {confusions} |"
            )
    return "\n".join(lines)


def answers(rows: list[tuple[str, dict, dict]]) -> str:
    out = []
    for stage, results, _facts in rows:
        cases = group(results, "chat").get("cases", {})
        failed = [
            f"{cid}: {c['detail']}" for cid, c in cases.items() if c["passed"] is False
        ]
        out.append(f"### {stage}\n")
        out.append(f"Failed graded items: {failed if failed else 'none'}\n")
        for cid, case in cases.items():
            if case["passed"] is None:
                out.append(
                    f"**{cid}** (unscored):\n\n> {case['answer'].strip()[:900]}\n"
                )
    return "\n".join(out)


def main(results_dir: Path) -> None:
    rows = []
    for path in sorted(results_dir.glob("*.json")):
        stage = re.sub(r"^.*?-\d{8}-\d{4}-?", "", path.stem) or path.stem
        rows.append(
            (stage, json.loads(path.read_text()), log_facts(path.with_suffix(".log")))
        )
    print("## Overview\n")
    print(overview(rows))
    print("\n## Image labeling throughput: crops per second (exact-class accuracy)\n")
    print(
        "Config `NcropsxM` = N crops per request, M requests in flight; `4crops_x1` is the pipeline's current pattern.\n"
    )
    print(throughput(rows))
    print(
        "\n## Crop size and contact sheets: accuracy, tokens per crop, crops/s (8 crops or tiles per request, 8 in flight)\n"
    )
    print(imgfmt_table(rows))
    print(
        "\n## One answer per cluster (one request per true class, up to 8 crops each)\n"
    )
    print(cluster_table(rows))
    print("\n## Original 17-26 MP photos: send as is or resize first (one at a time)\n")
    print(originals_table(rows))
    print(
        "\n## Class list: flat names vs the described catalog (per class, larger sample)\n"
    )
    print(catalog_table(rows))
    print("\n## Unscored answers and failed items\n")
    print(answers(rows))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("docs/test_results"))
