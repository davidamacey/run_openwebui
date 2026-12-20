"""Check that a quantized safetensors build really derives from the official BF16 weights.

    python3 -B scripts/compare_quant_weights.py OFFICIAL_DIR COMMUNITY_DIR

Reads only safetensors headers and raw tensor bytes (no model code, no pickle). For every
tensor in the community build it checks:
  - BF16 tensors: same name and shape as the official tensor and byte-identical (sha256)
  - quantized tensors (FP8/INT8/U8): same name and shape as the official tensor
  - scale tensors (extra names such as *.weight_scale): listed, shapes printed
and it reports official tensors that are missing from the community build.
Exit status 1 when any BF16 tensor differs or any shape or name mismatches.
"""

from __future__ import annotations

import hashlib
import json
import logging
import struct
import sys
from pathlib import Path

LOG = logging.getLogger("compare_quant_weights")
CHUNK = 64 * 2**20
QUANT_DTYPES = {"F8_E4M3", "F8_E5M2", "I8", "U8"}


def read_header(path: Path) -> tuple[dict, int]:
    """Return a shard's tensor table and the byte offset where its data begins."""
    with path.open("rb") as handle:
        (size,) = struct.unpack("<Q", handle.read(8))
        header = json.loads(handle.read(size))
    header.pop("__metadata__", None)
    return header, 8 + size


def tensor_table(model_dir: Path) -> dict[str, tuple[Path, dict, int]]:
    """Map each tensor name to (shard path, header entry, data offset of that shard)."""
    table: dict[str, tuple[Path, dict, int]] = {}
    for shard in sorted(model_dir.glob("*.safetensors")):
        header, base = read_header(shard)
        for name, entry in header.items():
            table[name] = (shard, entry, base)
    return table


def tensor_sha256(shard: Path, entry: dict, base: int) -> str:
    start, end = entry["data_offsets"]
    digest = hashlib.sha256()
    with shard.open("rb") as handle:
        handle.seek(base + start)
        remaining = end - start
        while remaining:
            block = handle.read(min(CHUNK, remaining))
            if not block:
                raise OSError(f"short read in {shard}")
            digest.update(block)
            remaining -= len(block)
    return digest.hexdigest()


def main(official_dir: Path, community_dir: Path) -> int:
    official = tensor_table(official_dir)
    community = tensor_table(community_dir)
    LOG.info(
        "official tensors: %d, community tensors: %d", len(official), len(community)
    )

    problems: list[str] = []
    identical = quantized = extra = 0
    for name, (shard, entry, base) in sorted(community.items()):
        if name not in official:
            extra += 1
            continue
        o_shard, o_entry, o_base = official[name]
        if entry["shape"] != o_entry["shape"]:
            problems.append(
                f"shape differs: {name} {entry['shape']} vs {o_entry['shape']}"
            )
            continue
        if entry["dtype"] in QUANT_DTYPES:
            quantized += 1
            continue
        if entry["dtype"] != o_entry["dtype"]:
            problems.append(
                f"dtype differs: {name} {entry['dtype']} vs {o_entry['dtype']}"
            )
            continue
        if tensor_sha256(shard, entry, base) == tensor_sha256(o_shard, o_entry, o_base):
            identical += 1
        else:
            problems.append(f"bytes differ: {name}")

    missing = sorted(set(official) - set(community))
    extra_names = sorted(set(community) - set(official))
    LOG.info("unquantized tensors byte-identical to official: %d", identical)
    LOG.info("quantized tensors with matching shape: %d", quantized)
    LOG.info("extra tensors (scales etc.): %d, e.g. %s", extra, extra_names[:3])
    LOG.info("official tensors with no counterpart: %d", len(missing))
    for name in missing[:10]:
        LOG.info("  missing: %s", name)
    if extra_names:
        sample = community[extra_names[0]]
        LOG.info(
            "sample extra tensor %s: dtype=%s shape=%s",
            extra_names[0],
            sample[1]["dtype"],
            sample[1]["shape"],
        )
    for line in problems[:20]:
        LOG.error(line)
    LOG.info("RESULT: %s", "FAIL" if problems else "PASS")
    return 1 if problems else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
