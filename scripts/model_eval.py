"""Graded quality and throughput checks for an OpenAI-compatible endpoint (vLLM or llama.cpp).

    python3 -B scripts/model_eval.py --port 8013 --model muse-glimmer --images DIR

Every item has a checkable answer, so runs on different models and setups can be compared:
  chat     graded prompts: arithmetic, logic, one-answer facts, JSON, exact format, and code
           that is run against unit tests in a restricted subprocess (see eval_cases.py)
  batch    one request sent concurrently at several widths, to measure batching throughput
  vision   a bar chart and a shapes image with exact answers, plus COCO photos scored on
           which large objects are present (annotations miss small objects, so counts are
           informational only)
  killboy  labeled vehicle crops from the killboy 81-class export, four per request with
           the pipeline's own prompt, one request at a time, scored on exact class and group
  tput     the same crops at several batch sizes and concurrency levels: crops/second and
           whether accuracy holds (the one-request-at-a-time pattern is the baseline)
  catalog  flat class list vs the pipeline's described catalog, per class (confusions, balanced accuracy)
  imgfmt   crop sizes and numbered contact-sheet layouts (eval_imaging.py)
  cluster  one answer per cluster of crops, as images or as one sheet (eval_imaging.py)
  originals  20 MP originals as is or resized: latency, tokens, agreement (eval_imaging.py)

Vision requests also record prompt tokens and seconds per image, because image cost varies
a lot between models and settings. COCO photos are public (CC BY); the killboy group reads
private crops from the NAS and only talks to the local server. Results are saved as JSON.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from eval_cases import CASES, grade
from eval_common import (
    DATA_VERSION,
    KILLBOY_SYSTEM,
    KILLBOY_USER,
    KILLBOY_USER_LEAN,
    body,
    class_catalog_text,
    crop_part,
    image_part,
    killboy_crops,
    parse_json,
    post,
    public,
    score_tiles,
    summarize,
)
from eval_imaging import run_cluster, run_imgfmt, run_originals
from eval_video import run_video

LOG = logging.getLogger("model_eval")
GROUPS = [
    "chat",
    "batch",
    "vision",
    "killboy",
    "tput",
    "imgfmt",
    "cluster",
    "originals",
    "catalog",
    "video",
]
COCO = Path("/mnt/nas/ai/datasets/op-public-fixtures/coco_import_20")
BIG_OBJECT = (
    0.02  # an annotated object must cover this share of the photo to count as "present"
)


def run_chat(base: str, model: str, effort: str) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for case in CASES:
        reply, secs = post(base, body(model, case.prompt, 3000, effort))
        res = summarize(reply, secs)
        passed, detail = grade(case, res["content"])
        res["passed"], res["detail"] = passed, detail
        if passed is None:
            res["answer"] = res["content"]  # unscored: kept for a human to read
        results[case.id] = res
        LOG.info("chat/%s: passed=%s %s", case.id, passed, public(res))
    scored = [r for r in results.values() if r["passed"] is not None]
    summary = {
        "passed": sum(bool(r["passed"]) for r in scored),
        "scored": len(scored),
        "single_stream_tokens_per_second": round(
            sum(r["tokens_per_second"] for r in scored) / len(scored), 1
        ),
    }
    LOG.info("chat score: %s", summary)
    return {"summary": summary, "cases": results}


def run_batch(base: str, model: str, effort: str, widths: list[int]) -> dict[str, Any]:
    prompt = next(c.prompt for c in CASES if c.id == "code_top_words")
    results: dict[str, Any] = {}
    for width in widths:
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=width) as pool:
            futures = [
                pool.submit(post, base, body(model, prompt, 300, effort))
                for _ in range(width)
            ]
            replies = [f.result() for f in futures]
        wall = time.monotonic() - start
        tokens = sum(r["usage"]["completion_tokens"] for r, _ in replies)
        results[str(width)] = {
            "wall_seconds": round(wall, 2),
            "completion_tokens": tokens,
            "aggregate_tokens_per_second": round(tokens / wall, 1),
        }
        LOG.info("batch x%d: %s", width, results[str(width)])
    return results


def coco_truth() -> list[dict[str, Any]]:
    data = json.loads((COCO / "annotations" / "instances.json").read_text())
    names = {c["id"]: c["name"] for c in data["categories"]}
    sizes = {i["id"]: i["width"] * i["height"] for i in data["images"]}
    any_cat: dict[int, set[str]] = {}
    big_cat: dict[int, set[str]] = {}
    counts: dict[int, Counter] = {}
    for ann in data["annotations"]:
        iid, cat = ann["image_id"], names[ann["category_id"]]
        any_cat.setdefault(iid, set()).add(cat)
        counts.setdefault(iid, Counter())[cat] += 1
        if ann["bbox"][2] * ann["bbox"][3] / sizes[iid] >= BIG_OBJECT:
            big_cat.setdefault(iid, set()).add(cat)
    return [
        {
            "path": COCO / "images" / Path(img["file_name"]).name,
            "any": any_cat.get(img["id"], set()),
            "big": big_cat.get(img["id"], set()),
            "counts": dict(counts.get(img["id"], Counter())),
        }
        for img in sorted(data["images"], key=lambda i: i["file_name"])
    ], sorted(names.values())


def ask_image(
    base: str, model: str, effort: str, prompt: str, paths: list[Path]
) -> dict[str, Any]:
    content = [{"type": "text", "text": prompt}, *[image_part(p) for p in paths]]
    reply, secs = post(base, body(model, content, 3000, effort))
    res = summarize(reply, secs)
    res["seconds_per_image"] = round(secs / len(paths), 2)
    return res


def run_vision(
    base: str, model: str, effort: str, images: Path | None
) -> dict[str, Any]:
    results: dict[str, Any] = {}

    chart = images / "chart.png" if images else None
    if chart and chart.exists():
        prompt = (
            "Read this chart. Reply with JSON only: "
            '{"title": str, "values": {"Q1": n, "Q2": n, "Q3": n, "Q4": n}, '
            '"highest": str, "circle_color": str}'
        )
        res = ask_image(base, model, effort, prompt, [chart])
        parsed = parse_json(res["content"]) or {}
        truth = {"Q1": 12, "Q2": 30, "Q3": 21, "Q4": 45}
        res["passed"] = (
            parsed.get("values") == truth
            and str(parsed.get("highest", "")).upper() == "Q4"
            and str(parsed.get("circle_color", "")).lower() == "red"
        )
        results["chart"] = res
        LOG.info("vision/chart: %s", public(res))

    shapes = images / "shapes.png" if images else None
    if shapes and shapes.exists():
        prompt = (
            "Count the shapes by color and type and read the text. Reply with JSON only: "
            '{"red_squares": n, "blue_circles": n, "green_triangles": n, "text": str}'
        )
        res = ask_image(base, model, effort, prompt, [shapes])
        parsed = parse_json(res["content"]) or {}
        res["passed"] = (
            parsed.get("red_squares") == 3
            and parsed.get("blue_circles") == 4
            and parsed.get("green_triangles") == 2
            and "4821" in str(parsed.get("text", ""))
        )
        results["shapes"] = res
        LOG.info("vision/shapes: %s", public(res))

    rows, categories = coco_truth()
    presence = []
    prompt = (
        "Which of these object types are clearly visible in this photo? Options: "
        f"{', '.join(categories)}. Reply with a JSON list of the option names only."
    )
    for row in [r for r in rows if r["big"]][:8]:
        res = ask_image(base, model, effort, prompt, [row["path"]])
        predicted = {str(x).lower() for x in (parse_json(res["content"]) or [])}
        hit = predicted & row["big"]
        presence.append(
            {
                "image": row["path"].name,
                "big_truth": sorted(row["big"]),
                "model": sorted(predicted),
                "recall": round(len(hit) / len(row["big"]), 2),
                "not_annotated": sorted(predicted - row["any"]),
                "seconds": res["seconds"],
                "prompt_tokens": res["prompt_tokens"],
            }
        )
        LOG.info("vision/coco: %s", presence[-1])
    results["coco_presence"] = {
        "mean_recall_of_large_objects": round(
            sum(p["recall"] for p in presence) / len(presence), 3
        ),
        "images": presence,
        "note": "not_annotated lists claims with no COCO annotation at all: "
        "possible false positives or objects COCO missed; read, do not score",
    }
    return results


def label_crops(
    base: str,
    model: str,
    effort: str,
    crops: list[dict[str, Any]],
    names: list[str],
    groups: dict[str, str],
    per_request: int,
    workers: int,
    style: str = "pipeline",
) -> dict[str, Any]:
    """Label crops, `per_request` crops per call, `workers` calls at once.

    style "pipeline" is the labeling pipeline's own prompt; "lean" asks for bare class names.
    """
    template = KILLBOY_USER_LEAN if style == "lean" else KILLBOY_USER
    listing = class_catalog_text() if style == "catalog" else ", ".join(names)
    prompt = template.format(names=listing)
    chunks = [crops[i : i + per_request] for i in range(0, len(crops), per_request)]

    def one(
        chunk: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any], dict]:
        content = [{"type": "text", "text": prompt}, *[crop_part(c) for c in chunk]]
        reply, secs = post(base, body(model, content, 4000, effort, KILLBOY_SYSTEM))
        res = summarize(reply, secs)
        parsed = parse_json(res["content"])
        listed = parsed if isinstance(parsed, list) else []
        if style == "lean":
            answers = {i: str(a).strip().lower() for i, a in enumerate(listed, start=1)}
        else:
            answers = {
                int(a["img"]): str(a.get("class", "")).strip().lower()
                for a in listed
                if isinstance(a, dict) and "img" in a
            }
        return chunk, res, answers

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outputs = list(pool.map(one, chunks))
    wall = time.monotonic() - start

    return score_tiles(
        outputs, groups, wall, per_request=per_request, workers=workers, style=style
    )


def run_killboy(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    """The pipeline's call pattern: 4 crops per request, one request at a time."""
    names, groups, crops = killboy_crops(count)
    summary = label_crops(base, model, effort, crops, names, groups, 4, 1)
    LOG.info("killboy: %s", {k: v for k, v in summary.items() if k != "rows"})
    for row in summary["rows"]:
        LOG.info("  %s truth=%s model=%s", row["image"], row["truth"], row["model"])
    return summary


# (crops per request, requests in flight, prompt style); the first is the pipeline's current pattern.
TPUT_CONFIGS = [
    (4, 1, "pipeline"),
    (4, 4, "pipeline"),
    (4, 8, "pipeline"),
    (4, 16, "pipeline"),
    (1, 16, "pipeline"),
    (8, 8, "pipeline"),
    (16, 4, "pipeline"),
    (8, 8, "lean"),
    (16, 4, "lean"),
    (16, 8, "lean"),
]


def run_tput(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    """Crops per second for the same crops under different batching and concurrency."""
    names, groups, crops = killboy_crops(count)
    results: dict[str, Any] = {}
    for per_request, workers, style in TPUT_CONFIGS:
        res = label_crops(
            base, model, effort, crops, names, groups, per_request, workers, style
        )
        res.pop("rows")
        prefix = "lean_" if style == "lean" else ""
        results[f"{prefix}{per_request}crops_x{workers}"] = res
        LOG.info("tput %s %dcrops x%d in flight: %s", style, per_request, workers, res)
    return results


def run_catalog(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    """Flat class list vs the pipeline's described catalog, per class, on a larger sample."""
    names, groups, crops = killboy_crops(count)
    results: dict[str, Any] = {}
    for style in ("pipeline", "catalog"):
        res = label_crops(base, model, effort, crops, names, groups, 4, 8, style)
        res.pop("rows")
        results[style] = res
        LOG.info("catalog study %s: %s", style, res)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True, help="served model name")
    parser.add_argument(
        "--effort", default="low", choices=["low", "medium", "high", "xhigh"]
    )
    parser.add_argument("--images", type=Path, help="dir from make_test_image.py")
    parser.add_argument("--widths", type=int, nargs="+", default=[1, 4, 8])
    parser.add_argument("--crops", type=int, default=40, help="killboy crops to label")
    parser.add_argument("--out", type=Path, help="write results JSON here")
    parser.add_argument("--only", choices=GROUPS, nargs="+")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    base = f"http://127.0.0.1:{args.port}"
    groups = args.only or GROUPS
    results: dict[str, Any] = {
        "model": args.model,
        "effort": args.effort,
        "data_version": DATA_VERSION,
    }
    runs = {
        "chat": lambda: run_chat(base, args.model, args.effort),
        "batch": lambda: run_batch(base, args.model, args.effort, args.widths),
        "vision": lambda: run_vision(base, args.model, args.effort, args.images),
        "killboy": lambda: run_killboy(base, args.model, args.effort, args.crops),
        "tput": lambda: run_tput(base, args.model, args.effort, args.crops),
        "catalog": lambda: run_catalog(base, args.model, args.effort, args.crops),
        "imgfmt": lambda: run_imgfmt(base, args.model, args.effort, args.crops),
        "cluster": lambda: run_cluster(base, args.model, args.effort),
        "originals": lambda: run_originals(base, args.model, args.effort),
        "video": lambda: run_video(base, args.model, args.effort),
    }
    failed = []
    for name in groups:
        # One failing group is recorded and the others still run.
        try:
            results[name] = runs[name]()
        except Exception as exc:  # noqa: BLE001 - a failed model call is a result for that sample, not a crash
            LOG.error("group %s FAILED: %s", name, exc)
            results[name] = {"error": str(exc)}
            failed.append(name)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2, default=str))
        LOG.info("saved %s", args.out)
    if failed:
        LOG.error("failed groups: %s", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
