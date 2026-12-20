"""Quick quality and throughput checks for an OpenAI-compatible vLLM endpoint.

    python3 -I scripts/model_eval.py --port 8013 --model muse-glimmer --chart chart.png

Runs four groups against the running server:
  chat     short reasoning, coding, factual and instruction prompts (one has a known answer)
  batch    the same request sent concurrently at several widths, to measure batching
  vision   a bar chart with known values, COCO photos with annotated object counts,
           and a batch of four vehicle images classified in one request
  killboy  labeled vehicle crops from the killboy 81-class export, four per request with
           the pipeline's own labeling prompt, scored against the true class

Vision images come from the public COCO fixtures (CC BY, see the fixtures README) and a
chart drawn by make_test_image.py. The killboy group reads private crops from the NAS and
only talks to the local server. Results are logged and saved as JSON.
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

from PIL import Image

LOG = logging.getLogger("model_eval")
COCO = Path("/mnt/nas/ai/datasets/op-public-fixtures/coco_import_20")
VEHICLES = ("car", "truck", "bus", "motorcycle", "bicycle")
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

CHAT_PROMPTS = {
    "reasoning": (
        "A train leaves at 14:10 and arrives at 17:45. It stops twice for 6 minutes "
        "each. How many minutes was it moving? Give the number and one line of working."
    ),
    "code": (
        "Write a Python function that returns the n most common words in a text, "
        "ignoring case and punctuation. Code only."
    ),
    "instruction": (
        "In exactly three bullet points, explain why mixing sliding-window and global "
        "attention layers reduces KV cache memory for long contexts."
    ),
    "facts": (
        "In five sentences, describe what the 1969 Ford Mustang Boss 429 is known for. "
        "Say plainly which details you are unsure of."
    ),
}
REASONING_ANSWER = "203"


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


def run_chat(base: str, model: str, effort: str) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name, prompt in CHAT_PROMPTS.items():
        reply, secs = post(base, body(model, prompt, 3000, effort))
        res = summarize(reply, secs)
        if name == "reasoning":
            res["correct"] = REASONING_ANSWER in res["content"]
        results[name] = res
        LOG.info("chat/%s: %s", name, {k: v for k, v in res.items() if k != "content"})
    return results


def run_batch(base: str, model: str, effort: str, widths: list[int]) -> dict[str, Any]:
    prompt = CHAT_PROMPTS["code"]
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
    counts: dict[int, Counter] = {}
    for ann in data["annotations"]:
        counts.setdefault(ann["image_id"], Counter())[names[ann["category_id"]]] += 1
    rows = []
    for img in sorted(data["images"], key=lambda i: i["file_name"]):
        c = counts.get(img["id"], Counter())
        rows.append(
            {
                "path": COCO / "images" / Path(img["file_name"]).name,
                "person": c["person"],
                "vehicles": sum(c[v] for v in VEHICLES),
                "dominant_vehicle": max(VEHICLES, key=lambda v: c[v])
                if any(c[v] for v in VEHICLES)
                else None,
            }
        )
    return rows


def run_vision(
    base: str, model: str, effort: str, chart: Path | None
) -> dict[str, Any]:
    results: dict[str, Any] = {}

    if chart and chart.exists():
        prompt = (
            "Read this chart. Reply with JSON only: "
            '{"title": str, "values": {"Q1": n, "Q2": n, "Q3": n, "Q4": n}, '
            '"highest": str, "circle_color": str}'
        )
        content = [{"type": "text", "text": prompt}, image_part(chart)]
        reply, secs = post(base, body(model, content, 3000, effort))
        res = summarize(reply, secs)
        parsed = parse_json(res["content"]) or {}
        truth = {"Q1": 12, "Q2": 30, "Q3": 21, "Q4": 45}
        res["values_correct"] = parsed.get("values") == truth
        res["highest_correct"] = str(parsed.get("highest", "")).upper() == "Q4"
        results["chart"] = res
        LOG.info("vision/chart: %s", {k: v for k, v in res.items() if k != "content"})

    rows = coco_truth()
    busy = [r for r in rows if r["person"] + r["vehicles"] >= 3][:4]
    count_prompt = (
        "Count the people and the road vehicles (cars, trucks, buses, motorcycles, "
        'bicycles) in this photo. Reply with JSON only: {"person": n, "vehicles": n}'
    )
    counts = []
    for row in busy:
        content = [{"type": "text", "text": count_prompt}, image_part(row["path"])]
        reply, secs = post(base, body(model, content, 3000, effort))
        res = summarize(reply, secs)
        parsed = parse_json(res["content"]) or {}
        counts.append(
            {
                "image": row["path"].name,
                "truth": {"person": row["person"], "vehicles": row["vehicles"]},
                "model": parsed,
                "seconds": res["seconds"],
                "completion_tokens": res["completion_tokens"],
            }
        )
        LOG.info("vision/count: %s", counts[-1])
    results["coco_counts"] = counts

    vehicles = [r for r in rows if r["dominant_vehicle"]][:4]
    registry = [*VEHICLES, "none"]
    label_prompt = (
        f"Each of the next {len(vehicles)} images shows road vehicles. For each image, in "
        f"order, give the class of the most prominent vehicle from {registry}. Reply "
        "with a JSON list of strings only."
    )
    content = [
        {"type": "text", "text": label_prompt},
        *[image_part(r["path"]) for r in vehicles],
    ]
    reply, secs = post(base, body(model, content, 3000, effort))
    res = summarize(reply, secs)
    labels = parse_json(res["content"])
    truth_labels = [r["dominant_vehicle"] for r in vehicles]
    results["vehicle_label_batch"] = {
        **{k: v for k, v in res.items() if k != "content"},
        "model": labels,
        "truth_most_common": truth_labels,
        "images": [r["path"].name for r in vehicles],
    }
    LOG.info("vision/label batch: %s", results["vehicle_label_batch"])
    return results


def killboy_crops(count: int) -> tuple[list[str], list[dict[str, Any]]]:
    """Pick labeled crops from the test split, spread over as many classes as possible."""
    registry = json.loads((KILLBOY_EXPORT / "class_registry.json").read_text())
    names = {
        c["class_id"]: c["class_name"]
        for c in registry["classes"]
        if not c["deprecated"]
    }
    by_class: dict[int, list[dict[str, Any]]] = {}
    for label_file in sorted((KILLBOY_EXPORT / "labels" / "test").glob("*.txt")):
        image = KILLBOY_EXPORT / "images" / "test" / f"{label_file.stem}.jpg"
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
    return [names[c] for c in sorted(names)], picked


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


def run_killboy(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    names, crops = killboy_crops(count)
    prompt = KILLBOY_USER.format(names=", ".join(names))
    rows: list[dict[str, Any]] = []
    seconds = 0.0
    tokens = 0
    for start in range(0, len(crops), 4):
        batch = crops[start : start + 4]
        content = [{"type": "text", "text": prompt}, *[crop_part(c) for c in batch]]
        reply, secs = post(base, body(model, content, 4000, effort, KILLBOY_SYSTEM))
        res = summarize(reply, secs)
        seconds += secs
        tokens += res["completion_tokens"]
        parsed = parse_json(res["content"])
        answers = {
            int(a["img"]): str(a.get("class", "")).strip().lower()
            for a in (parsed if isinstance(parsed, list) else [])
            if isinstance(a, dict) and "img" in a
        }
        for i, crop in enumerate(batch, start=1):
            rows.append(
                {
                    "image": crop["image"].name,
                    "truth": crop["class"],
                    "model": answers.get(i),
                    "correct": answers.get(i) == crop["class"],
                }
            )
        LOG.info(
            "killboy batch %d: %ss, %d tokens, finish=%s",
            start // 4 + 1,
            res["seconds"],
            res["completion_tokens"],
            res["finish"],
        )
    correct = sum(r["correct"] for r in rows)
    summary = {
        "crops": len(rows),
        "exact_class_correct": correct,
        "accuracy": round(correct / len(rows), 3) if rows else 0.0,
        "total_seconds": round(seconds, 1),
        "completion_tokens": tokens,
        "rows": rows,
    }
    LOG.info("killboy: %d/%d exact", correct, len(rows))
    for row in rows:
        LOG.info("  %s truth=%s model=%s", row["image"], row["truth"], row["model"])
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True, help="served model name")
    parser.add_argument(
        "--effort", default="low", choices=["low", "medium", "high", "xhigh"]
    )
    parser.add_argument("--chart", type=Path, help="chart from make_test_image.py")
    parser.add_argument("--widths", type=int, nargs="+", default=[1, 4, 8])
    parser.add_argument("--out", type=Path, help="write results JSON here")
    parser.add_argument("--crops", type=int, default=12, help="killboy crops to label")
    parser.add_argument(
        "--only", choices=["chat", "batch", "vision", "killboy"], nargs="+"
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    base = f"http://127.0.0.1:{args.port}"
    groups = args.only or ["chat", "batch", "vision", "killboy"]
    results: dict[str, Any] = {"model": args.model, "effort": args.effort}
    runs = {
        "chat": lambda: run_chat(base, args.model, args.effort),
        "batch": lambda: run_batch(base, args.model, args.effort, args.widths),
        "vision": lambda: run_vision(base, args.model, args.effort, args.chart),
        "killboy": lambda: run_killboy(base, args.model, args.effort, args.crops),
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
