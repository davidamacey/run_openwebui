"""Replay a tiny agent conversation against an OpenAI-compatible server to see whether the model sees its tool results and makes progress.

  tool_loop_probe.py --port 8020 --model gemma4-31b-qat [--steps 8] [--effort high] [--no-reasoning-echo]

The task: list the directory, write hello.py, then say done. Tools are faked here. For each step it prints the prompt tokens (they must GROW as tool results
are added), the tool calls the model made, and what it said. A healthy model lists once, writes the file, and finishes; a stuck one repeats the same call
with a flat prompt-token count (the Gemma 4 + OpenCode failure this was written to localize). Use it to compare chat templates, parsers and request fields.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from typing import Any

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a file or list a directory.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": "Write a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
]
TASK = "Create a file hello.py that prints hello world. First list the current directory with the read tool (path '.'), then write the file with the write tool, then reply with the word done."


def post(base: str, body: dict[str, Any]) -> dict[str, Any]:
    req = urllib.request.Request(
        f"{base}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.load(resp)


def fake_tool(name: str, args: dict[str, Any], written: list[str]) -> str:
    if name == "read":
        return "Read directory ., entries 1-2\nAGENTS.md\nopencode.jsonc"
    if name == "write":
        written.append(str(args.get("path")))
        return f"Wrote {args.get('path')}"
    return f"unknown tool {name}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh"])
    parser.add_argument(
        "--no-reasoning-echo",
        action="store_true",
        help="do not send the model's reasoning back in the assistant turn",
    )
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    messages: list[dict[str, Any]] = [{"role": "user", "content": TASK}]
    written: list[str] = []
    seen: list[str] = []
    for step in range(1, args.steps + 1):
        body: dict[str, Any] = {
            "model": args.model,
            "messages": messages,
            "tools": TOOLS,
            "tool_choice": "auto",
            "max_tokens": 2048,
        }
        if args.effort:
            body["reasoning_effort"] = args.effort
        reply = post(base, body)
        msg = reply["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        names = [
            f"{c['function']['name']}({c['function']['arguments'][:60]})" for c in calls
        ]
        print(
            f"step {step}: prompt_tokens={reply['usage']['prompt_tokens']} out={reply['usage']['completion_tokens']} calls={names} text={(msg.get('content') or '')[:80]!r}"
        )
        if not calls:
            print("model answered without a tool call: finished")
            break
        seen += names
        assistant: dict[str, Any] = {
            "role": "assistant",
            "content": msg.get("content") or "",
            "tool_calls": calls,
        }
        reasoning = msg.get("reasoning") or msg.get("reasoning_content")
        if reasoning and not args.no_reasoning_echo:
            assistant["reasoning_content"] = reasoning
        messages.append(assistant)
        for call in calls:
            try:
                call_args = json.loads(call["function"]["arguments"])
            except json.JSONDecodeError:
                call_args = {}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": fake_tool(call["function"]["name"], call_args, written),
                }
            )
    verdict = (
        "progress"
        if written
        else (
            "stuck (same calls repeated)"
            if len(set(seen)) <= 1 and len(seen) > 2
            else "no file written"
        )
    )
    print(
        json.dumps(
            {
                "steps": len(seen),
                "distinct_calls": len(set(seen)),
                "files_written": written,
                "verdict": verdict,
            }
        )
    )


if __name__ == "__main__":
    main()
