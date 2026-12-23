"""The parts of OpenCode 2's rule evaluation that the config tests rely on.

Source: https://opencode.ai/v2/docs/permissions and /v2/docs/policies (OpenCode 2.6.6): rules are combined in order and
the last match wins; `*` matches any run of characters (including `/`), `?` one; a shell pattern ending in ` *` also
matches the bare command; no matching rule means the base allow-all; a `tool.use` policy statement with `deny` hard-denies
`<action>:<value>` and no permission rule can lift it. The system config is evaluated last.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


def load_jsonc(path: Path) -> dict:
    """JSON with whole-line `//` comments (the only form these configs use)."""
    lines = path.read_text().splitlines()
    return json.loads("\n".join(x for x in lines if not x.lstrip().startswith("//")))


def matches(pattern: str, value: str) -> bool:
    bare = None
    if pattern.endswith(" *"):
        bare = pattern[:-2]
    regex = "".join(
        ".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern
    )
    if re.fullmatch(regex, value, flags=re.DOTALL):
        return True
    return bare is not None and matches(bare, value)


def policy(config: dict, action: str, resource: str) -> str:
    effect = "allow"
    for rule in config.get("policies", []):
        if rule["action"] == action and matches(rule["resource"], resource):
            effect = rule["effect"]
    return effect


def effect(config: dict, action: str, resource: str, extra: list | None = None) -> str:
    """allow / ask / deny for one tool check; `extra` are rules appended after the global ones (an agent's)."""
    if policy(config, "tool.use", f"{action}:{resource}") == "deny":
        return "deny"
    result = "allow"
    for rule in [*config.get("permissions", []), *(extra or [])]:
        if matches(rule["action"], action) and matches(rule["resource"], resource):
            result = rule["effect"]
    return result
