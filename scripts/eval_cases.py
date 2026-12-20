"""Graded chat cases for model_eval.py: every case has a machine-checkable answer.

Code cases run the model's function against unit tests in a restricted subprocess: only
allow-listed imports, no file/network/dynamic-code names, CPU and memory limits, empty
environment, throwaway working directory. Cases marked unscored are printed, never graded.
"""

from __future__ import annotations

import ast
import json
import re
import resource
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_IMPORTS = {
    "re", "collections", "math", "itertools", "string", "functools", "heapq", "bisect",
    "operator", "statistics", "typing",
}  # fmt: skip
BANNED_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "getattr",
    "setattr", "delattr", "breakpoint", "exit", "quit", "vars", "memoryview",
}  # fmt: skip


@dataclass
class Case:
    id: str
    kind: str  # math | word | json | format | code | unscored
    prompt: str
    expected: object = None
    tests: str = ""
    note: str = field(default="")
    avoid: tuple[str, ...] = ()  # wrong answers that must not appear in a word reply


CASES: list[Case] = [
    Case(
        "math", "math", "Compute 17 * 23 + 144 / 12. Reply with only the number.", 403
    ),
    Case(
        "train",
        "math",
        "A train leaves at 14:10 and arrives at 17:45. It stops twice for 6 minutes each. "
        "How many minutes was it moving? Give the number and one line of working.",
        203,
    ),
    Case(
        "seconds",
        "math",
        "How many seconds are in 3.5 hours? Reply with only the number.",
        12600,
    ),
    Case(
        "logic",
        "word",
        "Alice is taller than Bob. Bob is taller than Carol. Dave is shorter than Carol. "
        "Who is the second tallest? Reply with one word.",
        "Bob",
        avoid=("Alice", "Carol", "Dave"),
    ),
    Case(
        "fact_symbol",
        "word",
        "What is the chemical symbol for tungsten? Reply with only the symbol.",
        "W",
    ),
    Case(
        "fact_apollo",
        "word",
        "In what year did Apollo 11 land on the Moon? Reply with only the year.",
        "1969",
    ),
    Case(
        "fact_capital",
        "word",
        "What is the capital of Australia? Reply with one word.",
        "Canberra",
    ),
    Case(
        "fact_author",
        "word",
        "Who wrote the novel 'Pride and Prejudice'? Reply with the surname only.",
        "Austen",
    ),
    Case(
        "json",
        "json",
        'Extract the person from this sentence as JSON only, with keys "name" (string) and '
        '"age" (integer): "Ana Ortiz turned 31 last week."',
        {"name": "Ana Ortiz", "age": 31},
    ),
    Case(
        "format",
        "format",
        "Write exactly three bullet points about why backups matter. Each line must start "
        "with '- '. Write nothing else.",
        3,
    ),
    Case(
        "code_palindrome",
        "code",
        "Write a Python function is_palindrome(s) that returns True when s reads the same "
        "forwards and backwards, ignoring case and any non-alphanumeric characters. Code only.",
        tests=(
            "assert is_palindrome('A man, a plan, a canal: Panama') is True\n"
            "assert is_palindrome('race a car') is False\n"
            "assert is_palindrome('') is True\n"
            "assert is_palindrome('No lemon, no melon') is True\n"
        ),
    ),
    Case(
        "code_flatten",
        "code",
        "Write a Python function flatten(lst) that flattens arbitrarily nested lists into one "
        "flat list, keeping order. Code only.",
        tests=(
            "assert flatten([1, [2, [3, [4]], 5]]) == [1, 2, 3, 4, 5]\n"
            "assert flatten([]) == []\n"
            "assert flatten([[], [[]], 7]) == [7]\n"
            "assert flatten(['a', ['b']]) == ['a', 'b']\n"
        ),
    ),
    Case(
        "code_top_words",
        "code",
        "Write a Python function top_words(text, n) that returns the n most common words as a "
        "list of lowercase strings, ignoring case and punctuation. Break ties alphabetically. "
        "Code only.",
        tests=(
            "assert top_words('a b a c b a', 2) == ['a', 'b']\n"
            "assert top_words('The cat. The dog! the END', 1) == ['the']\n"
            "assert top_words('x y z', 3) == ['x', 'y', 'z']\n"
        ),
    ),
    Case(
        "open_boss429",
        "unscored",
        "In five sentences, describe what the 1969 Ford Mustang Boss 429 is known for. Say "
        "plainly which details you are unsure of.",
        note="Free-form facts: read the answer; known traps are the engine family (385 series, "
        "not FE) and production (about 1,360 over 1969-70).",
    ),
    Case(
        "open_kv",
        "unscored",
        "In exactly three bullet points, explain why mixing sliding-window and global "
        "attention layers reduces KV cache memory for long contexts.",
        note="Free-form explanation: read the answer.",
    ),
]


def numbers(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in re.findall(r"-?\d[\d,]*\.?\d*", text)]


def extract_code(text: str) -> str:
    match = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.DOTALL)
    return match.group(1) if match else text


def code_is_safe(code: str) -> tuple[bool, str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"syntax error: {exc.msg}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bad = [
                a.name
                for a in node.names
                if a.name.split(".")[0] not in ALLOWED_IMPORTS
            ]
        elif isinstance(node, ast.ImportFrom):
            bad = (
                []
                if (node.module or "").split(".")[0] in ALLOWED_IMPORTS
                else [node.module]
            )
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            bad = [node.id]
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            bad = [node.attr]
        else:
            continue
        if bad:
            return False, f"blocked: {bad}"
    return True, ""


def _limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 2**20, 512 * 2**20))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 * 2**20, 1 * 2**20))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def run_code_case(content: str, tests: str) -> tuple[bool, str]:
    code = extract_code(content)
    safe, why = code_is_safe(code)
    if not safe:
        return False, why
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "case.py"
        script.write_text(code + "\n\n" + tests)
        try:
            run = subprocess.run(
                [sys.executable, "-I", str(script)],
                check=False,
                cwd=tmp,
                env={},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
                preexec_fn=_limits,
            )
        except subprocess.TimeoutExpired:
            return False, "timeout"
    if run.returncode == 0:
        return True, ""
    return False, (run.stderr.strip().splitlines() or ["failed"])[-1][:200]


def grade(case: Case, content: str) -> tuple[bool | None, str]:
    """Return (passed, detail); passed is None for unscored cases."""
    text = content.strip()
    if case.kind == "unscored":
        return None, ""
    if case.kind == "math":
        nums = numbers(text)
        # Score the last number in the reply: working lines come first, the answer last.
        ok = bool(nums) and abs(nums[-1] - float(case.expected)) < 1e-6
        return ok, f"last number {nums[-1] if nums else None}"
    if case.kind == "word":
        # The answer must be the last word of a short reply, so naming several people fails.
        words = re.findall(r"[A-Za-z0-9']+", text)
        banned = {w.lower() for w in case.avoid}
        ok = (
            bool(words)
            and len(words) <= 8
            and words[-1].lower() == str(case.expected).lower()
            and not banned & {w.lower() for w in words}
        )
        return ok, text[:80]
    if case.kind == "json":
        match = re.search(r"\{.*\}", text, re.DOTALL)
        try:
            got = json.loads(match.group(0)) if match else None
        except json.JSONDecodeError:
            got = None
        return got == case.expected, str(got)[:100]
    if case.kind == "format":
        lines = [ln for ln in text.splitlines() if ln.strip()]
        ok = len(lines) == case.expected and all(ln.startswith("- ") for ln in lines)
        return ok, f"{len(lines)} lines"
    if case.kind == "code":
        return run_code_case(text, case.tests)
    raise ValueError(f"unknown kind {case.kind}")
