"""Shared helpers for the model evaluation scripts: requests, crops, images and scoring."""

from __future__ import annotations

import ast
import base64
import collections
import io
import json
import re
import time
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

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
# Same task with a reply of bare class names: no per-crop keys and no confidence field.
KILLBOY_USER_LEAN = (
    "Class names: {names}\n"
    "Classify each numbered crop, in order. Respond with a JSON array of class-name strings "
    'only, one per crop, for example ["a", "b"].'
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


# Bumped when the crop data changes in a way that makes old and new results incomparable.
# v1: export crops included the gray letterbox bars where a box touched the frame edge.
# v2: export crops are clipped to the photo area; originals are available (match_originals.py).
DATA_VERSION = "clipped-v2"
ORIGINALS_MAP = Path("/mnt/nas/ai/cache/model_eval/killboy_originals_map.json")
CANVAS = 1280  # the export images are the photo letterboxed onto a 1280 x 1280 canvas
ORIGINAL_CROP_LIMIT = 1344  # long side kept for a crop cut from an original


def load_originals_map() -> dict[str, dict[str, Any]]:
    """Export image name -> its original photo (path, width, height), from match_originals.py."""
    return json.loads(ORIGINALS_MAP.read_text()) if ORIGINALS_MAP.exists() else {}


def attach_originals(
    crops: list[dict[str, Any]], mapping: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The crops whose original photo is known, each carrying it under "orig"."""
    return [
        {**c, "orig": mapping[c["image"].name]}
        for c in crops
        if c["image"].name in mapping
    ]


@lru_cache(maxsize=512)
def original_crop(
    path: str, width: int, height: int, box: tuple[float, float, float, float]
) -> Image.Image:
    """Cut a labeled box (normalized to the letterboxed canvas) out of the full-size original."""
    cx, cy, bw, bh = box
    scale = width / CANVAS
    top = (CANVAS - CANVAS * height / width) / 2
    region = (
        max(0, int((cx - bw / 2) * CANVAS * scale)),
        max(0, int(((cy - bh / 2) * CANVAS - top) * scale)),
        min(width, int((cx + bw / 2) * CANVAS * scale)),
        min(height, int(((cy + bh / 2) * CANVAS - top) * scale)),
    )
    with Image.open(path) as img:
        crop = img.convert("RGB").crop(region)
    crop.thumbnail((ORIGINAL_CROP_LIMIT, ORIGINAL_CROP_LIMIT))
    return crop  # shared through the cache: callers copy before changing it


def crop_image(crop: dict[str, Any]) -> Image.Image:
    """Cut one labeled box out of its source: the original photo if known, else the export image."""
    if "orig" in crop:
        o = crop["orig"]
        return original_crop(o["path"], o["width"], o["height"], tuple(crop["box"]))
    with Image.open(crop["image"]) as img:
        w, h = img.size
        cx, cy, bw, bh = crop["box"]
        box = (
            max(0, int((cx - bw / 2) * w)),
            max(0, int((cy - bh / 2) * h)),
            min(w, int((cx + bw / 2) * w)),
            min(h, int((cy + bh / 2) * h)),
        )
        left, top, right, bottom = photo_area(str(crop["image"]))
        clipped = (
            max(box[0], left),
            max(box[1], top),
            min(box[2], right),
            min(box[3], bottom),
        )
        if clipped[2] - clipped[0] > 8 and clipped[3] - clipped[1] > 8:
            box = clipped
        return img.convert("RGB").crop(box)


@lru_cache(maxsize=1024)
def photo_area(path: str) -> tuple[int, int, int, int]:
    """The photo's rectangle inside a letterboxed export image (the gray padding excluded)."""
    with Image.open(path) as img:
        gray = img.convert("L")
        padding = Image.new("L", gray.size, 128)
        changed = ImageChops.difference(gray, padding).point(
            lambda v: 255 if v > 8 else 0
        )
        return changed.getbbox() or (0, 0, *gray.size)


def jpeg_part(img: Image.Image, max_side: int, with_size: bool = False) -> Any:
    """Shrink to at most `max_side` (never enlarge), encode as JPEG q90, return an image part.

    With `with_size` the result is `(part, encoded_bytes)`.
    """
    fitted = img.copy()
    fitted.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    fitted.save(buf, format="JPEG", quality=90)
    part, size = image_bytes_part(buf.getvalue())
    return (part, size) if with_size else part


def image_bytes_part(data: bytes) -> tuple[dict[str, Any], int]:
    """An image part for already-encoded JPEG bytes, and their size."""
    encoded = base64.b64encode(data).decode()
    return {
        "type": "image_url",
        "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
    }, len(data)


def crop_part(crop: dict[str, Any]) -> dict[str, Any]:
    """The pipeline's crop: cut the box and resize it to a 224 px JPEG."""
    return jpeg_part(crop_image(crop), 224)


def score_tiles(
    outputs: list[tuple[list[dict[str, Any]], dict[str, Any], dict]],
    groups: dict[str, str],
    wall: float,
    **extra: Any,
) -> dict[str, Any]:
    """Score per-crop answers against the truth; `extra` keys are copied into the result."""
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
    seen: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    confusions: collections.Counter[tuple[str, str | None]] = collections.Counter()
    for row in rows:
        seen[row["truth"]][1] += 1
        if row["correct"]:
            seen[row["truth"]][0] += 1
        else:
            confusions[(row["truth"], row["model"])] += 1
    by_class = dict(sorted(seen.items()))
    n = len(rows) or 1
    latencies = sorted(res["seconds"] for _c, res, _a in outputs)
    return {
        **extra,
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
        "by_class": by_class,
        "macro_accuracy": round(
            sum(c / t for c, t in by_class.values()) / len(by_class), 3
        ),
        "top_confusions": [
            {"truth": t, "model": m, "count": k}
            for (t, m), k in confusions.most_common(8)
        ],
        "rows": rows,
    }


TRITON_LABELER = Path("/mnt/nvm/repos/triton-api/src/services/killboy/gemma_labeler.py")


@lru_cache(maxsize=1)
def class_catalog_text() -> str:
    """The labeling pipeline's grouped, described class catalog (its `format_class_catalog`).

    The descriptions are read from the pipeline's source with `ast.literal_eval`; nothing from
    that repository is imported or executed.
    """
    descriptions: dict[str, str] = {}
    tree = ast.parse(TRITON_LABELER.read_text())
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and getattr(node.target, "id", "") == "_CLASS_DESCRIPTIONS"
        ):
            descriptions = ast.literal_eval(node.value)
    registry = json.loads((KILLBOY_EXPORT / "class_registry.json").read_text())
    by_group: dict[str, list[str]] = collections.defaultdict(list)
    for entry in registry["classes"]:
        if entry.get("deprecated"):
            continue
        name = entry["class_name"]
        described = f"{name} ({descriptions[name]})" if name in descriptions else name
        by_group[entry.get("group") or "other"].append(described)
    return "\n".join(f"{g}: {', '.join(sorted(by_group[g]))}" for g in sorted(by_group))
