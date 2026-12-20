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

Vision requests also record prompt tokens and seconds per image, because image cost varies
a lot between models and settings. COCO photos are public (CC BY); the killboy group reads
private crops from the NAS and only talks to the local server. Results are saved as JSON.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from eval_cases import CASES, grade
from PIL import Image

LOG = logging.getLogger("model_eval")
COCO = Path("/mnt/nas/ai/datasets/op-public-fixtures/coco_import_20")
KILLBOY_EXPORT = Path(
    "/mnt/nas/killboy_data/training/killboy_train_carsv7/exports/20260509T144425Z_v7-81class"
)
# Verbatim from triton-api src/services/killboy/gemma_labeler.py (_VEHICLE_SYSTEM and
# _VEHICLE_USER_TEMPLATE), the prompt the labeling pipeline sends to its vision model.
KILLBOY_SYSTEM = (
    "You are a vehicle photographer's assistant. Classify each numbered vehicle crop into one "
    "of the provided class names. If unsure, choose the most likely AND set confidence='low'. "
    "Return strict JSON only — no prose, no markdown."
)
KILLBOY_USER = (
    "Class names: {names}\n"
    "Label each numbered crop. Respond as a JSON array:\n"
    '[{{"img": 1, "class": "<name>", "confidence": "high|medium|low"}}, ...]'
)
BIG_OBJECT = (
    0.02  # an annotated object must cover this share of the photo to count as "present"
)


def post(base: str, body: dict[str, Any], timeout: int = 900) -> tuple[dict, float]:
    """POST a chat completion and return the parsed reply with its wall time."""
    req = urllib.request.Request(
        f"{base}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            reply = json.load(resp)
    except urllib.error.HTTPError as exc:
        # The response body holds the server's actual reason; a bare status code hides it.
        detail = exc.read().decode(errors="replace")[:600]
        raise RuntimeError(f"HTTP {exc.code} from {base}: {detail}") from exc
    return reply, time.monotonic() - start


def body(
    model: str, content: Any, max_tokens: int, effort: str, system: str | None = None
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
    if system:
        messages.insert(0, {"role": "system", "content": system})
    return {
        "model": model,
        "max_tokens": max_tokens,
        "reasoning_effort": effort,
        "messages": messages,
    }


def summarize(reply: dict, seconds: float) -> dict[str, Any]:
    msg = reply["choices"][0]["message"]
    reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
    tokens = reply["usage"]["completion_tokens"]
    return {
        "content": msg.get("content") or "",
        "reasoning_chars": len(reasoning),
        "prompt_tokens": reply["usage"]["prompt_tokens"],
        "completion_tokens": tokens,
        "seconds": round(seconds, 2),
        "tokens_per_second": round(tokens / seconds, 1) if seconds else 0.0,
        "finish": reply["choices"][0]["finish_reason"],
    }


def image_part(path: Path) -> dict[str, Any]:
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def parse_json(text: str) -> Any:
    match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def public(res: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in res.items() if k != "content"}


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


def killboy_crops(count: int) -> tuple[list[str], dict[str, str], list[dict[str, Any]]]:
    """Pick labeled crops spread evenly over the classes that have examples (13 of 81 here)."""
    registry = json.loads((KILLBOY_EXPORT / "class_registry.json").read_text())
    active = [c for c in registry["classes"] if not c["deprecated"]]
    names = {c["class_id"]: c["class_name"] for c in active}
    groups = {c["class_name"]: c.get("group") or "other" for c in active}
    by_class: dict[int, list[dict[str, Any]]] = {}
    for split in ("test", "val", "train"):
        for label_file in sorted((KILLBOY_EXPORT / "labels" / split).glob("*.txt")):
            image = KILLBOY_EXPORT / "images" / split / f"{label_file.stem}.jpg"
            for line in label_file.read_text().splitlines():
                cls, cx, cy, w, h = line.split()
                box = tuple(float(v) for v in (cx, cy, w, h))
                if int(cls) in names and image.exists() and min(box[2], box[3]) > 0.1:
                    crop = {"image": image, "box": box, "class": names[int(cls)]}
                    by_class.setdefault(int(cls), []).append(crop)
    picked: list[dict[str, Any]] = []
    queues = [by_class[c] for c in sorted(by_class)]
    while len(picked) < count and any(queues):
        for queue in queues:
            if queue and len(picked) < count:
                picked.append(queue.pop(0))
    return [names[c] for c in sorted(names)], groups, picked


def crop_part(crop: dict[str, Any]) -> dict[str, Any]:
    """Crop one labeled box and resize it to a 224 px JPEG, as the pipeline does."""
    with Image.open(crop["image"]) as img:
        w, h = img.size
        cx, cy, bw, bh = crop["box"]
        box = (
            max(0, int((cx - bw / 2) * w)),
            max(0, int((cy - bh / 2) * h)),
            min(w, int((cx + bw / 2) * w)),
            min(h, int((cy + bh / 2) * h)),
        )
        part = img.convert("RGB").crop(box)
    part.thumbnail((224, 224))
    buf = io.BytesIO()
    part.save(buf, format="JPEG", quality=90)
    data = base64.b64encode(buf.getvalue()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}


def label_crops(
    base: str,
    model: str,
    effort: str,
    crops: list[dict[str, Any]],
    names: list[str],
    groups: dict[str, str],
    per_request: int,
    workers: int,
) -> dict[str, Any]:
    """Label crops with the pipeline prompt, `per_request` crops per call, `workers` calls at once."""
    prompt = KILLBOY_USER.format(names=", ".join(names))
    chunks = [crops[i : i + per_request] for i in range(0, len(crops), per_request)]

    def one(
        chunk: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any], dict]:
        content = [{"type": "text", "text": prompt}, *[crop_part(c) for c in chunk]]
        reply, secs = post(base, body(model, content, 4000, effort, KILLBOY_SYSTEM))
        res = summarize(reply, secs)
        parsed = parse_json(res["content"])
        answers = {
            int(a["img"]): str(a.get("class", "")).strip().lower()
            for a in (parsed if isinstance(parsed, list) else [])
            if isinstance(a, dict) and "img" in a
        }
        return chunk, res, answers

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outputs = list(pool.map(one, chunks))
    wall = time.monotonic() - start

    rows: list[dict[str, Any]] = []
    for chunk, _res, answers in outputs:
        for i, crop in enumerate(chunk, start=1):
            got = answers.get(i)
            rows.append(
                {
                    "image": crop["image"].name,
                    "truth": crop["class"],
                    "model": got,
                    "correct": got == crop["class"],
                    "group_correct": got in groups
                    and groups[got] == groups[crop["class"]],
                    "valid_class": got in groups,
                }
            )
    n = len(rows) or 1
    latencies = sorted(res["seconds"] for _c, res, _a in outputs)
    return {
        "per_request": per_request,
        "workers": workers,
        "crops": len(rows),
        "wall_seconds": round(wall, 1),
        "crops_per_second": round(len(rows) / wall, 2),
        "seconds_per_crop": round(wall / n, 2),
        "request_latency_median": latencies[len(latencies) // 2],
        "request_latency_max": latencies[-1],
        "exact_correct": sum(r["correct"] for r in rows),
        "exact_accuracy": round(sum(r["correct"] for r in rows) / n, 3),
        "group_accuracy": round(sum(r["group_correct"] for r in rows) / n, 3),
        "invalid_class_names": sum(not r["valid_class"] for r in rows),
        "prompt_tokens_per_crop": round(
            sum(r["prompt_tokens"] for _c, r, _a in outputs) / n
        ),
        "completion_tokens_per_crop": round(
            sum(r["completion_tokens"] for _c, r, _a in outputs) / n
        ),
        "rows": rows,
    }


def run_killboy(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    """The pipeline's call pattern: 4 crops per request, one request at a time."""
    names, groups, crops = killboy_crops(count)
    summary = label_crops(base, model, effort, crops, names, groups, 4, 1)
    LOG.info("killboy: %s", {k: v for k, v in summary.items() if k != "rows"})
    for row in summary["rows"]:
        LOG.info("  %s truth=%s model=%s", row["image"], row["truth"], row["model"])
    return summary


# (crops per request, requests in flight): the first is the sequential baseline.
TPUT_CONFIGS = [(4, 1), (4, 4), (4, 8), (4, 16), (1, 16), (8, 8), (16, 4)]


def run_tput(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    """Crops per second for the same crops under different batching and concurrency."""
    names, groups, crops = killboy_crops(count)
    results: dict[str, Any] = {}
    for per_request, workers in TPUT_CONFIGS:
        res = label_crops(
            base, model, effort, crops, names, groups, per_request, workers
        )
        res.pop("rows")
        results[f"{per_request}crops_x{workers}"] = res
        LOG.info("tput %dcrops x%d in flight: %s", per_request, workers, res)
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
    parser.add_argument(
        "--only", choices=["chat", "batch", "vision", "killboy", "tput"], nargs="+"
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    base = f"http://127.0.0.1:{args.port}"
    groups = args.only or ["chat", "batch", "vision", "killboy", "tput"]
    results: dict[str, Any] = {"model": args.model, "effort": args.effort}
    runs = {
        "chat": lambda: run_chat(base, args.model, args.effort),
        "batch": lambda: run_batch(base, args.model, args.effort, args.widths),
        "vision": lambda: run_vision(base, args.model, args.effort, args.images),
        "killboy": lambda: run_killboy(base, args.model, args.effort, args.crops),
        "tput": lambda: run_tput(base, args.model, args.effort, args.crops),
    }
    failed = []
    for name in groups:
        # One failing group is recorded and the others still run.
        try:
            results[name] = runs[name]()
        except Exception as exc:  # noqa: BLE001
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
