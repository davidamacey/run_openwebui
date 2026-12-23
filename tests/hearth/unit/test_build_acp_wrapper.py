"""hearth/build/bin/hearth-opencode-acp: one agent turn at a time, with a wall-clock cap, around `opencode acp`.

Open Terminal starts the command once per chat turn AND to discover models (open_terminal/agents/discovery.py), and ends
it with SIGTERM to its process group (agents/sessions.py), so the limits apply to `session/prompt` only.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WRAPPER = ROOT / "hearth/build/bin/hearth-opencode-acp"

# A stand-in for OpenCode: answers every request; a prompt whose text is "hang" never gets an answer and starts a
# command in its own process group, as OpenCode's shell tool does.
FAKE = """#!{python}
import json, os, subprocess, sys, time
log = open(os.environ["FAKE_LOG"], "a")
log.write(json.dumps({{"argv": sys.argv[1:]}}) + "\\n"); log.flush()
for line in sys.stdin:
    message = json.loads(line)
    log.write(line); log.flush()
    if message.get("method") == "session/prompt" and message["params"].get("text") == "hang":
        child = subprocess.Popen(["sleep", "60"], start_new_session=True)
        open(os.environ["FAKE_LOG"] + ".child", "w").write(str(child.pid))
        continue
    if "id" in message and "method" in message:
        print(json.dumps({{"jsonrpc": "2.0", "id": message["id"], "result": {{"ok": message["method"]}}}}), flush=True)
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


class Wrapper:
    def __init__(self, tmp_path: Path, name: str, **env: str) -> None:
        fake = tmp_path / "opencode"
        if not fake.exists():
            fake.write_text(FAKE.format(python=sys.executable))
            fake.chmod(0o755)
        self.log = tmp_path / f"{name}.log"
        self.home = tmp_path / "home"
        self.home.mkdir(exist_ok=True)
        full = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.home),
            "HEARTH_OPENCODE_BIN": str(fake),
            "HEARTH_AGENT_LOCK": str(tmp_path / "agent.lock"),
            "HEARTH_SKILLS_DIR": str(tmp_path / "std-skills"),
            "FAKE_LOG": str(self.log),
            **env,
        }
        self.process = subprocess.Popen(
            [sys.executable, "-I", str(WRAPPER)],
            env=full,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            self.lines.put(line)

    def send(self, request_id, method: str, **params) -> None:
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            message["id"] = request_id
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def reply(self, timeout: float = 10) -> dict:
        return json.loads(self.lines.get(timeout=timeout))

    def received(self) -> list[str]:
        rows = [json.loads(x) for x in self.log.read_text().splitlines()]
        return [r["method"] for r in rows if "method" in r]

    def close(self) -> int:
        self.process.stdin.close()
        return self.process.wait(timeout=10)


@pytest.fixture
def start(tmp_path):
    running: list[Wrapper] = []

    def make(name: str = "a", **env: str) -> Wrapper:
        running.append(Wrapper(tmp_path, name, **env))
        return running[-1]

    yield make
    for wrapper in running:
        if wrapper.process.poll() is None:
            os.killpg(wrapper.process.pid, signal.SIGKILL)
            wrapper.process.wait()


def gone(pid: int) -> bool:
    for _ in range(100):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except FileNotFoundError:
            return True
        if state == "Z":
            return True
        time.sleep(0.05)
    return False


def test_runs_opencode_acp_and_passes_messages_both_ways(start):
    wrapper = start()
    wrapper.send(1, "initialize")
    assert wrapper.reply()["result"] == {"ok": "initialize"}
    wrapper.send(None, "session/cancel")
    wrapper.send(2, "session/prompt", text="hi")
    assert wrapper.reply() == {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {"ok": "session/prompt"},
    }
    assert wrapper.close() == 0
    assert json.loads(wrapper.log.read_text().splitlines()[0]) == {"argv": ["acp"]}
    assert wrapper.received() == ["initialize", "session/cancel", "session/prompt"]


def test_the_exit_code_of_opencode_is_kept(start):
    wrapper = start(FAKE_EXIT="3")
    assert wrapper.close() == 3


def test_a_second_turn_is_refused_while_one_runs_but_discovery_is_not(start):
    busy = start("busy")
    busy.send(1, "session/prompt", text="hang")
    # The wrapper reads its input in order, so an answer to a later request means the prompt already holds the slot
    # (polling for the fake's child file could time out under load and let the test run on with the slot free).
    busy.send(2, "initialize")
    assert busy.reply()["result"] == {"ok": "initialize"}
    other = start("other")
    other.send(1, "initialize")
    other.send(2, "session/new")
    assert other.reply()["result"] == {"ok": "initialize"}
    assert other.reply()["result"] == {"ok": "session/new"}

    other.send(3, "session/prompt", text="hi")

    refused = other.reply()
    assert refused["id"] == 3
    assert "already working" in refused["error"]["message"]
    assert "session/prompt" not in other.received()


def test_the_next_turn_may_start_once_the_reply_is_in(start):
    first = start("first")
    first.send(1, "session/prompt", text="hi")
    assert "result" in first.reply()
    second = start("second")
    second.send(1, "session/prompt", text="hi")
    assert "result" in second.reply()


def test_a_killed_turn_frees_the_slot(start):
    first = start("first")
    first.send(1, "session/prompt", text="hang")
    first.send(2, "initialize")
    first.reply()  # the prompt has been forwarded, so the slot is taken
    os.killpg(first.process.pid, signal.SIGTERM)  # as Open Terminal stops a session
    first.process.wait(timeout=10)
    second = start("second")
    second.send(1, "session/prompt", text="hi")
    assert "result" in second.reply()


def test_a_turn_past_the_wall_clock_limit_is_stopped_with_its_commands(start, tmp_path):
    wrapper = start(HEARTH_BUILD_MAX_S="1")
    wrapper.send(7, "session/prompt", text="hang")

    stopped = wrapper.reply(timeout=15)

    assert stopped["id"] == 7
    assert "time limit" in stopped["error"]["message"]
    assert "PROGRESS.md" in stopped["error"]["message"]
    wrapper.process.wait(timeout=20)
    assert gone(int((tmp_path / "a.log.child").read_text()))


@pytest.mark.parametrize("value", ["0", "-5", "soon"])
def test_a_bad_limit_refuses_to_start(start, value):
    wrapper = start(HEARTH_BUILD_MAX_S=value)
    assert wrapper.process.wait(timeout=10) != 0
    assert "HEARTH_BUILD_MAX_S" in wrapper.process.stderr.read()


def test_the_skill_paths_of_the_kit_resolve(start, tmp_path):
    wrapper = start()
    wrapper.close()
    link = tmp_path / "home/.claude/skills"
    assert link.is_symlink()
    assert os.readlink(link) == str(tmp_path / "std-skills")


def test_an_existing_skills_folder_is_left_alone(start, tmp_path):
    (tmp_path / "home/.claude/skills").mkdir(parents=True)
    wrapper = start()
    assert wrapper.close() == 0
    assert not (tmp_path / "home/.claude/skills").is_symlink()


def test_the_wrapper_is_executable():
    assert os.access(WRAPPER, os.X_OK)
