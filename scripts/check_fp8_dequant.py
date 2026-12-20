"""Check that block-128 FP8 weights are a faithful quantization of the official BF16 weights.

Runs on CPU inside the vLLM image (it has torch and safetensors); the host has neither:

    docker run --rm --cpus 4 --entrypoint python3 -v $PWD/scripts:/s:ro \
      -v /mnt/nas/ai/models/muse-glimmer-1.5:/models:ro IMAGE /s/check_fp8_dequant.py \
      /models/bf16/<rev> /models/fp8-community-abdulaziz/<rev> [sample-count]

For a spread of quantized tensors it dequantizes (fp8 value times its 128x128 block scale) and
reports the relative L2 error against the official BF16 tensor. A correct round-to-nearest e4m3
quantization gives about 2.6% on every tensor; a tampered or mismatched tensor stands out.
Exit status 1 when any sampled tensor is above 4% error.
"""

from __future__ import annotations

import sys
from pathlib import Path

import torch
from safetensors import safe_open

BLOCK = 128
LIMIT = 0.04


def shard_map(model_dir: Path) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    for shard in sorted(model_dir.glob("*.safetensors")):
        with safe_open(shard, framework="pt") as handle:
            for name in handle.keys():  # noqa: SIM118 - safe_open is not a mapping
                mapping[name] = shard
    return mapping


def load(mapping: dict[str, Path], name: str) -> torch.Tensor:
    with safe_open(mapping[name], framework="pt") as handle:
        return handle.get_tensor(name)


def main(official_dir: Path, community_dir: Path, count: int) -> int:
    official = shard_map(official_dir)
    community = shard_map(community_dir)
    scales = sorted(n for n in community if n.endswith(".weight_scale"))
    step = max(1, len(scales) // count)
    worst = 0.0
    for scale_name in scales[::step][:count]:
        name = scale_name.removesuffix("_scale")
        weight = load(community, name)
        scale = load(community, scale_name).float()
        reference = load(official, name).float()
        expanded = scale.repeat_interleave(BLOCK, 0).repeat_interleave(BLOCK, 1)
        dequant = weight.float() * expanded[: weight.shape[0], : weight.shape[1]]
        error = ((dequant - reference).norm() / reference.norm()).item()
        worst = max(worst, error)
        print(
            f"{name}: shape={tuple(weight.shape)} dtype={weight.dtype} rel_l2={error:.4%}"
        )
    print(f"worst relative L2 error: {worst:.4%} (limit {LIMIT:.0%})")
    print("RESULT:", "PASS" if worst < LIMIT else "FAIL")
    return 0 if worst < LIMIT else 1


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            int(sys.argv[3]) if len(sys.argv) > 3 else 12,
        )
    )
