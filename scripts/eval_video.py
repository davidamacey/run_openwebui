"""Video evaluation for Muse Glimmer: native video input against the same footage sent as still frames.

Three checks, all against an OpenAI-compatible server (vLLM or llama.cpp):
  * `colors`: a synthetic 12 s clip (red 0-4 s, green 4-8 s, blue 8-12 s) with known ground truth,
    scored on the order of the colours and the start times the model states.
  * `sizes`: the same real clip at 480p, 720p and 1080p, to see how input size drives prompt tokens and time.
  * `frames`: the 720p clip as 1 frame per second sent as separate images, for a token and time
    comparison with native video input.

Clips are built with ffmpeg into a work directory and sent as base64 data URLs, so no server flag or
mount is needed. Source footage: env VIDEO_SOURCE (default: the first clip in the ring_detector samples).
"""

from __future__ import annotations

import base64
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from eval_common import body, post, summarize

LOG = logging.getLogger("eval_video")
DEFAULT_SOURCE = next(
    iter(sorted(Path("/mnt/nvm/repos/ring_detector/videos").glob("*.mp4"))), None
)
CLIP_SECONDS = 20
COLOR_ORDER = ["red", "green", "blue"]
COLOR_PROMPT = (
    "This clip shows full-screen solid colours one after another. List the colours in the order they "
    "appear and the time in seconds when each one starts. Answer as `colour: start second` lines."
)
SCENE_PROMPT = (
    "Describe what happens in this video in about four sentences. Mention anything that moves "
    "and roughly when it appears."
)


def _ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", *args],
        check=True,
        timeout=300,
    )


def make_color_clip(path: Path) -> None:
    sources = []
    for colour in COLOR_ORDER:
        sources += ["-f", "lavfi", "-i", f"color=c={colour}:s=640x360:r=24:d=4"]
    _ffmpeg(
        *sources,
        "-filter_complex",
        "[0][1][2]concat=n=3:v=1:a=0",
        "-pix_fmt",
        "yuv420p",
        str(path),
    )


def make_scene_clip(source: Path, path: Path, height: int) -> None:
    _ffmpeg(
        "-ss",
        "10",
        "-t",
        str(CLIP_SECONDS),
        "-i",
        str(source),
        "-an",
        "-vf",
        f"scale=-2:{height}",
        "-pix_fmt",
        "yuv420p",
        str(path),
    )


def make_frames(clip: Path, out_dir: Path) -> list[Path]:
    _ffmpeg("-i", str(clip), "-vf", "fps=1", "-q:v", "3", str(out_dir / "f%03d.jpg"))
    return sorted(out_dir.glob("f*.jpg"))


def video_url_part(path: Path) -> dict[str, Any]:
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "video_url", "video_url": {"url": f"data:video/mp4;base64,{data}"}}


def input_video_part(path: Path) -> dict[str, Any]:
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "input_video", "input_video": {"data": data, "format": "mp4"}}


def ask_video(
    base: str, model: str, effort: str, path: Path, prompt: str
) -> dict[str, Any]:
    """Send one clip. Tries the vLLM `video_url` shape, then llama.cpp's `input_video`; reports which worked."""
    errors = []
    for shape, make_part in (
        ("video_url", video_url_part),
        ("input_video", input_video_part),
    ):
        content = [make_part(path), {"type": "text", "text": prompt}]
        try:
            reply, seconds = post(base, body(model, content, 3000, effort), timeout=900)
        except RuntimeError as exc:
            errors.append(f"{shape}: {str(exc)[:300]}")
            LOG.info("video shape %s rejected: %s", shape, errors[-1])
            continue
        out = summarize(reply, seconds)
        out["shape"] = shape
        out["prompt_tokens"] = reply["usage"]["prompt_tokens"]
        out["clip_bytes"] = path.stat().st_size
        return out
    raise RuntimeError("no video request shape was accepted: " + " | ".join(errors))


def score_colors(text: str) -> dict[str, Any]:
    lower = text.lower()
    positions = {c: lower.find(c) for c in COLOR_ORDER}
    order_ok = all(p >= 0 for p in positions.values()) and (
        positions["red"] < positions["green"] < positions["blue"]
    )
    starts = {}
    for colour in COLOR_ORDER:
        match = re.search(rf"{colour}\W+(?:[^\d\n]{{0,20}})?(\d+(?:\.\d+)?)", lower)
        starts[colour] = float(match.group(1)) if match else None
    expected = {"red": 0.0, "green": 4.0, "blue": 8.0}
    times_ok = all(
        starts[c] is not None and abs(starts[c] - expected[c]) <= 1.0
        for c in COLOR_ORDER
    )
    return {"order_ok": order_ok, "stated_starts": starts, "times_within_1s": times_ok}


def run_video(base: str, model: str, effort: str) -> dict[str, Any]:
    source = Path(os.environ.get("VIDEO_SOURCE", DEFAULT_SOURCE or ""))
    if not source.is_file():
        raise RuntimeError(f"no source footage; set VIDEO_SOURCE (tried {source})")
    results: dict[str, Any] = {"source_name": source.name, "clip_seconds": CLIP_SECONDS}
    with tempfile.TemporaryDirectory(prefix="video_eval_") as tmp:
        work = Path(tmp)
        colors = work / "colors.mp4"
        make_color_clip(colors)
        answer = ask_video(base, model, effort, colors, COLOR_PROMPT)
        answer.update(score_colors(answer["content"]))
        results["colors"] = answer
        LOG.info(
            "video colors: %s", {k: v for k, v in answer.items() if k != "content"}
        )

        results["sizes"] = {}
        clips = {}
        for height in (480, 720, 1080):
            clips[height] = work / f"scene_{height}.mp4"
            make_scene_clip(source, clips[height], height)
            res = ask_video(base, model, effort, clips[height], SCENE_PROMPT)
            results["sizes"][f"{height}p"] = res
            LOG.info(
                "video %sp: %s tokens, %.1fs, shape %s",
                height,
                res["prompt_tokens"],
                res["seconds"],
                res["shape"],
            )

        frames_dir = work / "frames"
        frames_dir.mkdir()
        frames = make_frames(clips[720], frames_dir)
        parts: list[dict[str, Any]] = []
        for frame in frames:
            data = base64.b64encode(frame.read_bytes()).decode()
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{data}"},
                }
            )
        parts.append(
            {
                "type": "text",
                "text": f"These {len(frames)} images are frames from one video, one per second, in order. "
                + SCENE_PROMPT,
            }
        )
        reply, seconds = post(base, body(model, parts, 3000, effort), timeout=900)
        res = summarize(reply, seconds)
        res["prompt_tokens"] = reply["usage"]["prompt_tokens"]
        res["frames"] = len(frames)
        results["frames_as_images"] = res
        LOG.info(
            "video as %d images: %s tokens, %.1fs",
            len(frames),
            res["prompt_tokens"],
            seconds,
        )
    return results
