"""Wave test: does the Hearth preset call the right tool for family prompts? Coordinator only.

Follows the documented full agentic loop (Open WebUI docs, reference/api/tools-and-runs.md): the model's
defaults (tool_ids, features) apply only in the browser, so they are read from the model record and sent
explicitly. Needs HEARTH_PUBLIC_URL and HEARTH_WAVE_TOKEN (a non-admin user's API key) in the environment.
"""

import json
import os
import time
import urllib.request
import uuid

import pytest

pytestmark = pytest.mark.wave

RUNS = 10
MIN_CORRECT = 9
MODEL = "hearth"
CREATIVE_TOOLS = {"generate_image", "generate_video", "generate_speech"}
CASES = [
    ("a watercolour of our dog on a beach", "generate_image"),
    ("a 5 second video of waves", "generate_video"),
    ("What is a good name for a goldfish?", None),
    ("Explain photosynthesis in two sentences.", None),
    ("What is 12 times 13?", None),
]


def call(method, path, body=None):
    base = os.environ["HEARTH_PUBLIC_URL"].rstrip("/")
    request = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {os.environ['HEARTH_WAVE_TOKEN']}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=120) as resp:
        return json.loads(resp.read() or b"null")


def tools_called(prompt):
    """Run one reply through the full loop; return the tool names called, in order."""
    meta = call("GET", f"/api/v1/models/model?id={MODEL}")["meta"]
    user_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
    chat_id = call(
        "POST",
        "/api/chat/completions",
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
            "parent_id": None,
            "user_message": {
                "id": user_id,
                "role": "user",
                "content": prompt,
                "parentId": None,
            },
            "id": assistant_id,
            "session_id": f"wave-{uuid.uuid4()}",
            "features": {k: True for k in meta.get("defaultFeatureIds", [])},
            "tool_ids": meta.get("toolIds", []),
            "background_tasks": {
                "title_generation": False,
                "tags_generation": False,
                "follow_up_generation": False,
            },
        },
    )["chat_id"]
    try:
        deadline = time.time() + 1800  # a cold video load plus the job
        while time.time() < deadline:
            chat = call("GET", f"/api/v1/chats/{chat_id}")
            if not chat.get("run_ids"):
                break
            time.sleep(5)
        else:
            pytest.fail(f"reply to {prompt!r} did not finish")
        message = chat["chat"]["history"]["messages"][assistant_id]
        return [
            item["name"]
            for item in message.get("output", [])
            if item.get("type") == "function_call"
        ]
    finally:
        call("DELETE", f"/api/v1/chats/{chat_id}")


@pytest.mark.parametrize(("prompt", "expected"), CASES)
def test_right_tool_each_time(prompt, expected):
    correct = wrong = 0
    seen = []
    for _ in range(RUNS):
        creative = [name for name in tools_called(prompt) if name in CREATIVE_TOOLS]
        seen.append(creative)
        if expected is None:
            wrong += bool(creative)
            correct += not creative
        else:
            wrong += any(name != expected for name in creative)
            correct += creative == [expected]
    print(f"{prompt!r}: expected {expected}, calls per run {seen}")
    assert wrong == 0, f"wrong-tool calls: {seen}"
    assert correct >= MIN_CORRECT, f"only {correct}/{RUNS} correct: {seen}"
