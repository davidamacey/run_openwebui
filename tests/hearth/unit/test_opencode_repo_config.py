"""opencode/opencode.jsonc: local models only, with web search and web fetch on for current documentation."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencode_rules import effect, load_jsonc, policy

CONFIG = load_jsonc(Path(__file__).resolve().parents[3] / "opencode/opencode.jsonc")


def test_web_search_uses_exa_and_no_other_provider():
    """With no provider set OpenCode asks the user to pick one, so the config names it."""
    assert CONFIG["websearch"] == {"provider": "exa"}
    assert policy(CONFIG, "websearch.use", "exa") == "allow"
    for other in ("parallel", "firecrawl", "tavily", "perplexity"):
        assert policy(CONFIG, "websearch.use", other) == "deny"


@pytest.mark.parametrize(
    ("action", "resource"),
    [("webfetch", "https://docs.python.org/3/"), ("websearch", "fastapi lifespan")],
)
def test_web_tools_are_allowed(action, resource):
    assert effect(CONFIG, action, resource) == "allow"
    explicit = [r for r in CONFIG["permissions"] if r["action"] == action]
    assert explicit == [{"action": action, "resource": "*", "effect": "allow"}]


def test_local_providers_only_and_the_old_denials_stay():
    assert policy(CONFIG, "provider.use", "openai") == "deny"
    assert policy(CONFIG, "provider.use", "glimmer-gptq") == "allow"
    assert effect(CONFIG, "shell", "git push origin main") == "deny"
    assert effect(CONFIG, "shell", "sudo ls") == "deny"
    assert effect(CONFIG, "read", "app/.env") == "deny"
