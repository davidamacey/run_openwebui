"""Find the full-resolution original of each labeled killboy export image.

    nice -n 19 ionice -c3 python3 -B scripts/match_originals.py OUT.json

The export images are 1280 x 1280 letterboxed copies (the photo centered on a gray canvas). The
file names (img_0427.jpg) repeat across shooting days, so names only give candidates (every file
with that name under the killboy data folders); each candidate is compared with the export image as a tiny thumbnail and the closest one wins when it
is clearly better than the runner-up. Output: {export file name: {path, width, height, diff}}.
Private paths: keep the output out of the repo (default location is the NAS cache folder).
"""

from __future__ import annotations

import collections
import json
import logging
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

LOG = logging.getLogger("match_originals")
EXPORT = Path(
    "/mnt/nas/killboy_data/training/killboy_train_carsv7/exports/20260509T144425Z_v7-81class"
)
ORIGINALS_ROOT = Path("/mnt/nas/killboy_data")
SKIP_FOLDERS = {"training", "killboy_state"}  # derived data, not photos
CANVAS = 1280
THUMB = (48, 32)
MAX_DIFF = 14.0  # mean absolute difference on a 0-255 scale
SURE_DIFF = 8.0  # a candidate this close ends the search for that name
MIN_MARGIN = 3.0  # the best candidate must beat the runner-up by this much


def thumb(img: Image.Image) -> list[int]:
    return list(img.convert("L").resize(THUMB, Image.BILINEAR).getdata())


def export_content(path: Path, width: int, height: int) -> Image.Image:
    """The photo region of a letterboxed export image, for an original of `width` x `height`."""
    content_h = round(CANVAS * height / width)
    top = (CANVAS - content_h) // 2
    with Image.open(path) as img:
        return img.crop((0, top, CANVAS, top + content_h)).copy()


def original_thumb(path: Path) -> tuple[list[int], int, int]:
    with Image.open(path) as img:
        width, height = img.size
        img.draft("RGB", (width // 8, height // 8))
        return thumb(img), width, height


def mean_abs_diff(a: list[int], b: list[int]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def match_one(item: tuple[str, str, list[str]]) -> tuple[str, dict | None]:
    """Best original for one export image, or None. Stops early on a near-identical candidate."""
    name, export_path, candidates = item
    scored: list[tuple[float, str, int, int]] = []
    for original in sorted(candidates):
        small, width, height = original_thumb(Path(original))
        diff = mean_abs_diff(
            thumb(export_content(Path(export_path), width, height)), small
        )
        scored.append((diff, original, width, height))
        if diff <= SURE_DIFF:
            break
    scored.sort()
    if not scored or scored[0][0] > MAX_DIFF:
        return name, None
    if (
        scored[0][0] > SURE_DIFF
        and len(scored) > 1
        and scored[1][0] - scored[0][0] < MIN_MARGIN
    ):
        return name, None
    diff, original, width, height = scored[0]
    return name, {
        "path": original,
        "width": width,
        "height": height,
        "diff": round(diff, 2),
    }


def main(out: Path, workers: int = 3) -> int:
    exports = {
        p.name: p
        for split in ("test", "val", "train")
        for p in (EXPORT / "images" / split).glob("*.jpg")
    }
    wanted = {name.lower() for name in exports}
    candidates: dict[str, list[str]] = collections.defaultdict(list)
    for folder, dirs, files in os.walk(ORIGINALS_ROOT):
        if Path(folder) == ORIGINALS_ROOT:
            dirs[:] = [d for d in dirs if d not in SKIP_FOLDERS]
        for file_name in files:
            if file_name.lower() in wanted:
                candidates[file_name.lower()].append(os.path.join(folder, file_name))
    LOG.info(
        "%d candidate files for %d names",
        sum(map(len, candidates.values())),
        len(wanted),
    )

    jobs = [
        (n, str(path), candidates.get(n.lower(), []))
        for n, path in sorted(exports.items())
    ]
    result: dict[str, dict] = {}
    unmatched: list[str] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for done, (name, match) in enumerate(pool.map(match_one, jobs), start=1):
            if match:
                result[name] = match
            else:
                unmatched.append(name)
            if done % 20 == 0:
                LOG.info("%d/%d done, %d matched", done, len(jobs), len(result))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1))
    LOG.info(
        "matched %d of %d export images (%d unmatched)",
        len(result),
        len(exports),
        len(unmatched),
    )
    if result:
        diffs = sorted(v["diff"] for v in result.values())
        LOG.info(
            "match diff: median %.2f, worst %.2f (limit %.1f)",
            diffs[len(diffs) // 2],
            diffs[-1],
            MAX_DIFF,
        )
    LOG.info("unmatched: %s", unmatched[:20])
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    default = Path("/mnt/nas/ai/cache/model_eval/killboy_originals_map.json")
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else default))
