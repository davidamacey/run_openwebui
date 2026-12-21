#!/usr/bin/env python3
"""Print the Hearth status feed (JSON on stdin) as a table: pools, then every model of every kind."""

from __future__ import annotations

import json
import sys


def main() -> int:
    feed = json.load(sys.stdin)
    print(f"profile {feed['profile']}")
    for pool in feed["pools"]:
        print(f"pool {pool['name']}: {pool['used_mb']} of {pool['limit_mb']} MiB used")
    print(
        f"{'id':24} {'kind':14} {'state':12} {'gpu':4} {'MiB':7} {'busy':5} capabilities"
    )
    for m in feed["models"]:
        gpu = "-" if m["gpu"] is None else m["gpu"]
        vram = "-" if m["vram_mb"] is None else m["vram_mb"]
        caps = ",".join(m.get("capabilities") or [])
        reason = f"  ({m['reason']})" if m.get("reason") else ""
        print(
            f"{m['id']:24} {m['kind']:14} {m['state']:12} {gpu!s:4} {vram!s:7} {'yes' if m['busy'] else 'no':5} {caps}{reason}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
