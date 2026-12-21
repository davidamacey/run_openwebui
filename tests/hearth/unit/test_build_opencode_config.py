"""The sandbox's system OpenCode config (/etc/opencode/opencode.jsonc), rendered by scripts/hearth_render.py.

`opencode_rules` reproduces OpenCode 2.6.6 rule evaluation; hard denials are `tool.use` policies, which a project's own
config or agent file cannot lift (https://opencode.ai/v2/docs/policies).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from opencode_rules import effect, load_jsonc, policy

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "hearth_render", ROOT / "scripts/hearth_render.py"
)
render_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render_script)


def rendered(tmp_path: Path, profile: str) -> dict:
    assert render_script.main(["--profile", profile, "--out", str(tmp_path)]) == 0
    return load_jsonc(tmp_path / "opencode/opencode.jsonc")


@pytest.fixture(scope="module")
def config(tmp_path_factory) -> dict:
    return rendered(tmp_path_factory.mktemp("generated"), "one-card")


@pytest.mark.parametrize(
    ("profile", "context"), [("one-card", 262144), ("two-card", 131072)]
)
def test_context_limit_is_the_servers_max_model_len(tmp_path, profile, context):
    model = rendered(tmp_path, profile)["providers"]["glimmer"]["models"][
        "muse-glimmer-gptq"
    ]
    assert model["limit"] == {"context": context, "output": 16384}


def test_glimmer_is_the_only_provider_at_xhigh(config):
    assert list(config["providers"]) == ["glimmer"]
    settings = config["providers"]["glimmer"]["settings"]
    assert settings["baseURL"] == "http://glimmer:8000/v1"
    assert settings["reasoningEffort"] == "xhigh"
    assert config["model"] == "glimmer/muse-glimmer-gptq"
    assert policy(config, "provider.use", "glimmer") == "allow"
    for other in ("openai", "anthropic", "opencode"):
        assert policy(config, "provider.use", other) == "deny"


def test_web_on_with_one_search_provider_and_no_mcp_or_sharing(config):
    assert config["websearch"] == {"provider": "exa"}
    assert policy(config, "websearch.use", "exa") == "allow"
    assert policy(config, "websearch.use", "parallel") == "deny"
    assert policy(config, "mcp.use", "open-webui") == "deny"
    assert (config["share"], config["update"]) == ("disabled", "disable")


def test_the_build_agent_is_the_default_with_a_step_cap_and_the_same_rules(config):
    """Agent rules are applied after global ones; repeating ours on the agent puts them after a project's."""
    agent = config["agents"]["hearth-build"]
    assert config["default_agent"] == "hearth-build"
    assert (agent["mode"], agent["steps"]) == ("primary", 400)
    assert agent["permissions"] == config["permissions"]
    assert "system" not in agent  # a system prompt would replace OpenCode's own


def test_no_agent_without_the_step_cap_can_be_picked(config):
    """The chat can switch agents; OpenCode's own build and plan agents have no step cap."""
    assert config["agents"]["build"] == {"disabled": True}
    assert config["agents"]["plan"] == {"disabled": True}


def test_owner_kit_is_wired_in(config):
    assert config["skills"] == ["/opt/std/skills"]
    assert config["instructions"] == ["/opt/std/AGENTS.global.md"]


ALLOWED = [
    "git status",
    'git commit -m "feat: add push button"',
    "git merge --no-ff change/20261221-x",
    "python3 -m venv .venv",
    ".venv/bin/pytest -v",
    "pytest -v",
    "pip install -r requirements.txt",
    "uv sync",
    "npm run check",
    "npx --yes prettier --check .",
    "node server.js",
    "ruff check .",
    "pre-commit run --all-files",
    "make test",
    "scripts/check.sh",
    "bash scripts/setup.sh",
    'hearth-new-project chores "a chore tracker"',
    "hearth-projects",
    "hearth-check",
    "mkdir -p src",
    "ls -la",
    "rg TODO src",
]
ASKED = [
    "rm -rf build",
    "curl http://localhost:8000/health",
    "wget https://example.org/x",
    "chmod 600 data.db",
    "kill 123",
    "apt-get install nginx",
]
DENIED = [
    "git push",
    "git push origin main",
    "git -C /home/user/projects/a push origin main",
    "git -c core.hooksPath=/dev/null push",
    "git --git-dir=.git push --all",
    "gh pr create",
    "docker ps",
    "docker compose up -d",
    "sudo apt-get update",
    "su root",
    "ssh somewhere",
    "scp a somewhere:b",
    "bash",
    "sh",
    "bash -s",
    "sh -s -- --yes",
]


@pytest.mark.parametrize(
    ("command", "expected"),
    [(c, "allow") for c in ALLOWED]
    + [(c, "ask") for c in ASKED]
    + [(c, "deny") for c in DENIED],
)
def test_shell_commands(config, command, expected):
    assert effect(config, "shell", command) == expected


@pytest.mark.parametrize("command", DENIED)
def test_a_project_cannot_lift_a_denial(config, command):
    everything = [{"action": "shell", "resource": "*", "effect": "allow"}]
    assert effect(config, "shell", command, extra=everything) == "deny"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (".env", "deny"),
        ("app/.env", "deny"),
        ("app/.env.production", "deny"),
        ("app/.env.example", "allow"),
        ("README.md", "allow"),
    ],
)
def test_env_files_are_not_readable(config, path, expected):
    assert effect(config, "read", path) == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/mnt/nas/*", "deny"),
        ("/etc/*", "deny"),
        ("/home/user/.ssh/*", "deny"),
        ("/opt/std/standards/*", "allow"),
        ("/home/user/projects/other/*", "allow"),
        ("/tmp/fresh-clone/*", "allow"),
        ("/home/user/.local/share/opencode/tool-output/*", "allow"),
    ],
)
def test_paths_outside_the_working_folder(config, path, expected):
    assert effect(config, "external_directory", path) == expected


@pytest.mark.parametrize(
    "action", ["webfetch", "websearch", "edit", "glob", "grep", "skill"]
)
def test_working_tools_do_not_ask(config, action):
    assert effect(config, action, "anything") == "allow"


def test_project_commands(config):
    commands = config["commands"]
    assert set(commands) == {"new-project", "projects", "change", "check", "handoff"}
    assert all(c["description"] and c["template"] for c in commands.values())
    assert "$ARGUMENTS" in commands["new-project"]["template"]
    assert "$ARGUMENTS" in commands["change"]["template"]
