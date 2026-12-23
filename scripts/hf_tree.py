#!/usr/bin/python3
"""Print the file list of a Hugging Face repo revision as JSON, with the sha256 of every LFS file.

    hf_tree.py REPO REVISION

Same shape as the public tree API (`type`, `path`, `size`, `lfs.oid`), but listed through huggingface_hub so the saved
login is used: gated repos hide the checksums from anonymous callers. The token is read by the library and never printed.
"""

from __future__ import annotations

import json
import sys

from huggingface_hub import HfApi


def main() -> int:
    """List one repo revision."""
    repo, revision = sys.argv[1], sys.argv[2]
    rows = []
    for item in HfApi().list_repo_tree(repo, revision=revision, recursive=True):
        if not hasattr(item, "size"):
            continue
        row = {"type": "file", "path": item.path, "size": item.size}
        if item.lfs is not None:
            row["lfs"] = {"oid": item.lfs.sha256}
        rows.append(row)
    json.dump(rows, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
