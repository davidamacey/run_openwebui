"""Print 'loop' if an OpenCode JSON event stream shows the agent stuck repeating one tool call, else 'ok'.

  agent_progress_check.py events.jsonl [--repeat 40]

Stuck means the last N tool calls are identical (same tool and input). A healthy agent varies its calls; a degenerate one re-reads the same file for hours.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("events", type=Path)
    parser.add_argument("--repeat", type=int, default=40)
    args = parser.parse_args()

    calls: list[str] = []
    try:
        lines = args.events.read_text(errors="ignore").splitlines()
    except OSError:
        print("ok")
        return
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "tool_use":
            part = event.get("part", {})
            calls.append(
                f"{part.get('tool')}|{json.dumps(part.get('state', {}).get('input'), sort_keys=True)}"
            )
    tail = calls[-args.repeat :]
    print("loop" if len(tail) == args.repeat and len(set(tail)) == 1 else "ok")
    sys.exit(0)


if __name__ == "__main__":
    main()
