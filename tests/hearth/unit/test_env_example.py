""".env.example matches the code: what compose reads is listed, and nothing is listed that nothing reads."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / ".env.example"

# scripts/hearth.sh computes these on every compose call, so a value in .env would be overwritten.
SET_BY_HEARTH_SH = {"HEARTH_UID", "HEARTH_GID", "HEARTH_GPU_LEASE_GID"}

# `NAME=value`, or `# NAME=default` for an optional setting.
ENTRY = re.compile(r"^(?:# )?([A-Z][A-Z0-9_]*)=(.*)$")
# `$$` is compose's escape for a literal dollar sign.
INTERPOLATION = re.compile(r"(?<!\$)\$\{?([A-Z_][A-Z0-9_]*)")
# hearth_env_init.sh writes .env; naming a key there is not reading it.
WRITERS = {"hearth_env_init.sh"}


def code_lines(path: Path) -> str:
    """The file without its comment lines."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(x for x in lines if not x.lstrip().startswith("#"))


def compose_files() -> list[Path]:
    return [ROOT / "docker-compose.yaml", *sorted((ROOT / "compose").glob("*.yaml"))]


def reader_files() -> list[Path]:
    scripts = [
        p
        for pattern in ("*.sh", "*.py")
        for p in (ROOT / "scripts").glob(pattern)
        if p.name not in WRITERS
    ]
    return [
        *compose_files(),
        *scripts,
        *(ROOT / "hearth" / "gateway" / "hearth_gateway").glob("*.py"),
        *(ROOT / "hearth" / "webui" / "tools").glob("*.valves.json"),
        ROOT / "hearth" / "registry.yaml",
    ]


def listed() -> list[str]:
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    return [m.group(1) for x in lines if (m := ENTRY.match(x))]


def test_every_variable_compose_reads_is_listed():
    used: dict[str, str] = {}
    for path in compose_files():
        for name in INTERPOLATION.findall(code_lines(path)):
            used.setdefault(name, path.name)
    missing = {
        k: v
        for k, v in used.items()
        if k not in set(listed()) and k not in SET_BY_HEARTH_SH
    }
    assert not missing, f"add to .env.example: {missing}"


def test_the_exempt_variables_really_are_set_by_hearth_sh():
    script = code_lines(ROOT / "scripts" / "hearth.sh")
    assert [n for n in sorted(SET_BY_HEARTH_SH) if f"{n}=" not in script] == []


def test_nothing_is_listed_that_nothing_reads():
    code = "\n".join(code_lines(p) for p in reader_files())
    unread = [n for n in listed() if not re.search(rf"\b{n}\b", code)]
    assert unread == []


def test_each_entry_is_listed_once_with_a_comment_above_it():
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    bare = [
        m.group(1)
        for above, x in zip(["", *lines], lines, strict=False)
        if (m := ENTRY.match(x))
        and not (above.startswith("# ") and not ENTRY.match(above))
    ]
    assert bare == [], "each entry needs its own comment line"
    names = listed()
    assert sorted({n for n in names if names.count(n) > 1}) == []


def test_no_value_looks_real_but_is_a_placeholder():
    placeholder = re.compile(r"change_me|your_\w+_here|/path/to/", re.IGNORECASE)
    found = [
        line
        for line in EXAMPLE.read_text(encoding="utf-8").splitlines()
        if (m := ENTRY.match(line)) and placeholder.search(m.group(2))
    ]
    assert found == []
