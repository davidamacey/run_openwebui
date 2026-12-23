"""Image-handling studies for crop labeling: what to send, in what shape, at what size.

Three groups, all scored against ground truth where it exists:

imgfmt     the same labeled crops sent (a) as separate images at several crop sizes and
           (b) tiled into numbered contact sheets of several layouts and cell sizes;
           accuracy per tile, tokens per crop and crops per second at a fixed concurrency
cluster    one answer per cluster instead of one per crop: crops of one true class sent
           together (as separate images or as one sheet), asked for the single class
originals  whole 17-26 MP photos sent as the original file or resized to several long sides;
           latency, request size, prompt tokens and agreement with the full-size answer
           (the dataset's own class names come from earlier model runs, so they are shown
           for reference, not as truth)
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from eval_common import (
    KILLBOY_SYSTEM,
    attach_originals,
    body,
    crop_image,
    image_bytes_part,
    jpeg_part,
    killboy_crops,
    load_originals_map,
    parse_json,
    post,
    score_tiles,
    summarize,
)
from PIL import Image, ImageDraw, ImageFont, ImageOps

LOG = logging.getLogger("model_eval")
SOURCE_ROWS = Path(
    "/mnt/nas/killboy_data/training/killboy_train_carsv7/exports/vehicle_sample_test/plates.jsonl"
)
WORKERS = 8

CROP_PROMPT = (
    "Class names: {names}\n"
    "Classify each numbered image, in order. Respond with a JSON array of {n} class-name "
    "strings only, one per image."
)
SHEET_PROMPT = (
    "Class names: {names}\n"
    "The image is a grid of {n} tiles. Each tile has a white number on a black box in its "
    "top-left corner, numbered 1 to {n} in reading order (left to right, top to bottom). "
    "Classify the vehicle in each numbered tile. Respond with a JSON array of {n} class-name "
    "strings only, in tile order."
)
CLUSTER_PROMPT = (
    "Class names: {names}\n"
    "{what} the same kind of vehicle. Reply with JSON only: "
    '{{"class": "<name>"}}'
)

# (name, kind, crops per request, crop size or cell size in px, grid columns)
# (name, kind, crops per request, crop size or cell size in px, grid columns, source)
# source "export": the 1280 px export image (crops there top out near 400 px);
#        "orig": the crop cut from the full-size original photo (up to 1344 px);
#        "paired": the export-image crop of the same boxes as "orig", the like-for-like baseline.
IMGFMT_CONFIGS = [
    ("crops_112", "crops", 8, 112, 0, "export"),
    ("crops_224", "crops", 8, 224, 0, "export"),
    ("crops_336", "crops", 8, 336, 0, "export"),
    ("crops_448", "crops", 8, 448, 0, "export"),
    ("sheet_2x2_t224", "sheet", 4, 224, 2, "export"),
    ("sheet_3x3_t224", "sheet", 9, 224, 3, "export"),
    ("sheet_3x3_t336", "sheet", 9, 336, 3, "export"),
    ("sheet_4x4_t224", "sheet", 16, 224, 4, "export"),
    ("paired_export_224", "crops", 8, 224, 0, "paired"),
    ("orig_224", "crops", 8, 224, 0, "orig"),
    ("orig_336", "crops", 8, 336, 0, "orig"),
    ("orig_448", "crops", 8, 448, 0, "orig"),
    ("orig_672", "crops", 8, 672, 0, "orig"),
    ("orig_896", "crops", 8, 896, 0, "orig"),
    ("orig_sheet_3x3_t336", "sheet", 9, 336, 3, "orig"),
    ("orig_sheet_3x3_t448", "sheet", 9, 448, 3, "orig"),
]
ORIGINAL_SIDES = [None, 2048, 1568, 1024, 768]  # None = the original file, untouched


def sheet_part(images: list[Image.Image], tile: int, cols: int) -> dict[str, Any]:
    """Tile images into a grid with a numbered label in each cell's top-left corner."""
    rows = math.ceil(len(images) / cols)
    sheet = Image.new("RGB", (cols * tile, rows * tile), (118, 118, 118))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=max(14, tile // 9))
    pad = 3
    for i, img in enumerate(images):
        fitted = img.copy()
        fitted.thumbnail((tile - 2 * pad, tile - 2 * pad))
        x0, y0 = (i % cols) * tile, (i // cols) * tile
        sheet.paste(
            fitted, (x0 + (tile - fitted.width) // 2, y0 + (tile - fitted.height) // 2)
        )
        right, bottom = draw.textbbox((x0 + 4, y0 + 2), str(i + 1), font=font)[2:]
        draw.rectangle((x0, y0, right + 4, bottom + 3), fill=(0, 0, 0))
        draw.text((x0 + 4, y0 + 2), str(i + 1), fill=(255, 255, 255), font=font)
    return jpeg_part(sheet, max(sheet.size))


def tile_run(
    base: str,
    model: str,
    effort: str,
    names: list[str],
    groups: dict[str, str],
    crops: list[dict[str, Any]],
    config: tuple[str, str, int, int, int, str],
) -> dict[str, Any]:
    """Label `crops` with one image format; each request holds `per_request` crops."""
    name, kind, per_request, size, cols, source = config
    class_list = ", ".join(names)
    chunks = [crops[i : i + per_request] for i in range(0, len(crops), per_request)]

    def one(
        chunk: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any], dict]:
        images = [crop_image(c) for c in chunk]
        if kind == "sheet":
            text = SHEET_PROMPT.format(names=class_list, n=len(chunk))
            parts = [sheet_part(images, size, cols)]
        else:
            text = CROP_PROMPT.format(names=class_list, n=len(chunk))
            parts = [jpeg_part(img, size) for img in images]
        content = [{"type": "text", "text": text}, *parts]
        reply, secs = post(base, body(model, content, 4000, effort, KILLBOY_SYSTEM))
        res = summarize(reply, secs)
        parsed = parse_json(res["content"])
        listed = parsed if isinstance(parsed, list) else []
        return (
            chunk,
            res,
            {i: str(a).strip().lower() for i, a in enumerate(listed, start=1)},
        )

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        outputs = list(pool.map(one, chunks))
    result = score_tiles(
        outputs,
        groups,
        time.monotonic() - start,
        config=name,
        kind=kind,
        source=source,
        size=size,
        per_request=per_request,
    )
    result.pop("rows")
    return result


def run_imgfmt(base: str, model: str, effort: str, count: int) -> dict[str, Any]:
    names, groups, crops = killboy_crops(count)
    with_original = attach_originals(crops, load_originals_map())
    paired = [{k: v for k, v in c.items() if k != "orig"} for c in with_original]
    sources = {"export": crops, "orig": with_original, "paired": paired}
    LOG.info(
        "imgfmt: %d crops, %d with an original photo", len(crops), len(with_original)
    )
    results: dict[str, Any] = {}
    for config in IMGFMT_CONFIGS:
        use = sources[config[5]]
        if not use:
            results[config[0]] = {
                "error": f"no crops for source {config[5]} (run match_originals.py)"
            }
            continue
        try:
            results[config[0]] = tile_run(
                base, model, effort, names, groups, use, config
            )
            LOG.info("imgfmt %s: %s", config[0], results[config[0]])
        except Exception as exc:  # noqa: BLE001 - one bad config must not hide the rest
            LOG.error("imgfmt %s FAILED: %s", config[0], exc)
            results[config[0]] = {"error": str(exc)}
    return results


def cluster_run(
    base: str,
    model: str,
    effort: str,
    names: list[str],
    clusters: dict[str, list[dict[str, Any]]],
    mode: str,
) -> dict[str, Any]:
    class_list = ", ".join(names)

    def one(item: tuple[str, list[dict[str, Any]]]) -> dict[str, Any]:
        truth, members = item
        images = [crop_image(c) for c in members]
        if mode == "sheet":
            cols = math.ceil(math.sqrt(len(images)))
            what = f"All {len(images)} tiles in this grid show"
            parts = [sheet_part(images, 224, cols)]
        else:
            what = f"All {len(images)} images show"
            parts = [jpeg_part(img, 224) for img in images]
        content = [
            {
                "type": "text",
                "text": CLUSTER_PROMPT.format(names=class_list, what=what),
            },
            *parts,
        ]
        reply, secs = post(base, body(model, content, 4000, effort, KILLBOY_SYSTEM))
        res = summarize(reply, secs)
        parsed = parse_json(res["content"])
        got = (
            str(parsed.get("class", "")).strip().lower()
            if isinstance(parsed, dict)
            else None
        )
        return {
            "truth": truth,
            "model": got,
            "correct": got == truth,
            "crops": len(members),
            **res,
        }

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows = list(pool.map(one, clusters.items()))
    wall = time.monotonic() - start
    covered = sum(r["crops"] for r in rows)
    return {
        "mode": mode,
        "clusters": len(rows),
        "crops_covered": covered,
        "correct": sum(r["correct"] for r in rows),
        "accuracy": round(sum(r["correct"] for r in rows) / len(rows), 3),
        "wall_seconds": round(wall, 1),
        "crops_covered_per_second": round(covered / wall, 2),
        "prompt_tokens_per_cluster": round(
            sum(r["prompt_tokens"] for r in rows) / len(rows)
        ),
        "completion_tokens_per_cluster": round(
            sum(r["completion_tokens"] for r in rows) / len(rows)
        ),
        "wrong": [
            {"truth": r["truth"], "model": r["model"]} for r in rows if not r["correct"]
        ],
    }


def run_cluster(
    base: str, model: str, effort: str, per_cluster: int = 8, minimum: int = 4
) -> dict[str, Any]:
    """One request per true class, up to `per_cluster` crops of it, asked for the single class."""
    names, _groups, crops = killboy_crops(10_000)
    by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for crop in crops:
        by_class[crop["class"]].append(crop)
    clusters = {
        k: v[:per_cluster] for k, v in sorted(by_class.items()) if len(v) >= minimum
    }
    results: dict[str, Any] = {}
    for mode in ("crops", "sheet"):
        try:
            results[mode] = cluster_run(base, model, effort, names, clusters, mode)
            LOG.info("cluster %s: %s", mode, results[mode])
        except Exception as exc:  # noqa: BLE001 - a failed model call is a result for that sample, not a crash
            LOG.error("cluster %s FAILED: %s", mode, exc)
            results[mode] = {"error": str(exc)}
    return results


def original_photos(count: int) -> list[dict[str, Any]]:
    """A deterministic spread of original photos (and the class name an earlier run gave them)."""
    photos: list[dict[str, Any]] = []
    with SOURCE_ROWS.open() as handle:
        for index, line in enumerate(handle):
            if index % 6000:
                continue
            row = json.loads(line)
            path = Path(row["image_path"])
            if path.exists():
                photos.append({"path": path, "dataset_class": row.get("class_name")})
            if len(photos) == count:
                break
    return photos


def resized_part(path: Path, long_side: int | None) -> tuple[dict[str, Any], int]:
    """The original file as is (long_side None) or a JPEG resized to `long_side`."""
    if long_side is None:
        return image_bytes_part(path.read_bytes())
    with Image.open(path) as img:
        img.draft("RGB", (long_side, long_side))  # lets the JPEG decoder skip work
        fitted = ImageOps.exif_transpose(img).convert("RGB")
    return jpeg_part(fitted, long_side, with_size=True)


def run_originals(base: str, model: str, effort: str, count: int = 6) -> dict[str, Any]:
    names, _groups, _crops = killboy_crops(1)
    class_list = ", ".join(names)
    prompt = (
        f"Class names: {class_list}\nWhat is the most prominent vehicle in this photo? "
        'Reply with JSON only: {"class": "<name>"}'
    )
    photos = original_photos(count)
    rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    reference: dict[str, str | None] = {}
    for photo in photos:
        for side in ORIGINAL_SIDES:
            label = "original" if side is None else f"long_side_{side}"
            try:
                part, size = resized_part(photo["path"], side)
                content = [{"type": "text", "text": prompt}, part]
                reply, secs = post(
                    base,
                    body(model, content, 3000, effort, KILLBOY_SYSTEM),
                    timeout=1200,
                )
                res = summarize(reply, secs)
                parsed = parse_json(res["content"])
                got = (
                    str(parsed.get("class", "")).strip().lower()
                    if isinstance(parsed, dict)
                    else None
                )
                if side is None:
                    reference[photo["path"].name] = got
                rows[label].append(
                    {
                        "photo": photo["path"].name,
                        "seconds": res["seconds"],
                        "prompt_tokens": res["prompt_tokens"],
                        "megabytes": round(size / 1e6, 2),
                        "model": got,
                        "agrees_with_original": got
                        == reference.get(photo["path"].name),
                        "matches_dataset_name": got == photo["dataset_class"],
                    }
                )
            except Exception as exc:  # noqa: BLE001 - record per call, keep going
                LOG.error("originals %s %s FAILED: %s", photo["path"].name, label, exc)
                rows[label].append(
                    {"photo": photo["path"].name, "error": str(exc)[:300]}
                )
    results: dict[str, Any] = {}
    for label, items in rows.items():
        ok = [r for r in items if "error" not in r]
        n = len(ok) or 1
        results[label] = {
            "photos": len(items),
            "errors": len(items) - len(ok),
            "mean_seconds": round(sum(r["seconds"] for r in ok) / n, 2),
            "mean_prompt_tokens": round(sum(r["prompt_tokens"] for r in ok) / n),
            "mean_megabytes": round(sum(r["megabytes"] for r in ok) / n, 2),
            "agrees_with_original": sum(r["agrees_with_original"] for r in ok),
            "matches_dataset_name": sum(r["matches_dataset_name"] for r in ok),
            "rows": items,
        }
        LOG.info(
            "originals %s: %s",
            label,
            {k: v for k, v in results[label].items() if k != "rows"},
        )
    return results
