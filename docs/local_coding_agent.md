# Local coding agent: OpenCode on the home-lab models

Status 2026-12-20: OpenCode 2.6.6 installed and its config validated against the local model list; **no coding session has been run yet**
(the model tests come first). Everything below marked "untested" has not been tried here.

## Install and update

```
scripts/install_opencode.sh          # official installer, fetched to a file and reviewed, no shell-file edits; binary in ~/.opencode/bin
opencode --version                   # linked as ~/.local/bin/opencode
opencode upgrade                     # later updates (the CLI updates itself); `opencode upgrade --method curl` forces the method
```

Why this method: OpenCode's docs list the installer script first; the npm package is the same artifact. Apt has no package; the Canonical snap
(`snap info opencode`) exists but trails upstream (2/stable was 2.4.4 when 2.6.6 was current, and plain `snap install opencode` gives the old v1 line),
and installing it needs sudo. Source of truth: https://opencode.ai/docs/ . The installer's behaviour was read before running (no sudo; downloads only
from opencode.ai metadata and the npm registry).

## Config: local only

`opencode/opencode.jsonc` is the template (docs: /docs/config, /docs/providers, /docs/models, /docs/policies). `scripts/opencode_project_init.sh <dir> [provider/model]`
copies it into a project as `opencode.jsonc`. It defines one OpenAI-compatible provider per server and denies every other model provider
(`policies`, last match wins), turns web search (Exa, no key) and web fetch on for current documentation, turns sharing off and sets `update: notify` (a version check against opencode.ai; use `disable` to stop that too).
vLLM auto-discovery starts models with tools disabled, so the models are listed explicitly with `capabilities.tools: true`.

| Provider / model | Server to start first | Port |
|---|---|---|
| `glimmer-gptq/muse-glimmer-gptq` (recommended) | `GLIMMER_GPTQ_MAX_LEN=131072 scripts/stack.sh glimmer-gptq+glimmer-gptq-draft up -d vllm-glimmer-gptq` | 8018 |
| `glimmer-bf16/muse-glimmer` | `scripts/stack.sh glimmer up -d vllm-glimmer` (GPU 0+2) | 8013 |
| `glimmer-gguf/muse-glimmer-gguf` | `LLAMA_GLIMMER_PARALLEL=1 scripts/stack.sh gguf up -d llama-glimmer` | 8015 |
| `qwen38/qwen38-27b-fp8` | `scripts/stack.sh qwen up -d vllm-qwen38-fp8` | 8019 |
| `gemma4-31b/gemma4-31b-qat`, `gemma4-12b/gemma4-12b-qat` | `scripts/stack.sh gemma4 up -d vllm-gemma4-31b-qat` (or `-12b-qat`) | 8020, 8021 |

Only one GPU 0 server at a time; check the GPUs are free (OpenTranscribe has priority). Agent prompts are long: use at least 64k context, 128k is better.
Meta says to run Glimmer at reasoning effort `high` or `xhigh` for coding (our labeling tests ran at `low`); the template sets `reasoningEffort: high`
(untested whether OpenCode passes it as `reasoning_effort` to vLLM).

## Skills and instructions (your Claude setup carries over)

OpenCode discovers skills in `~/.claude/skills` and a project's `.claude/skills` (docs: /docs/skills, "compatibility" sources) next to its own
`~/.config/opencode/skills` and `.opencode/skills`; the same `SKILL.md` frontmatter works. It reads `AGENTS.md` and falls back to `CLAUDE.md`
(/docs/instructions). So the standards in `~/.claude/CLAUDE.md` and the skills (docker-dev, lane-waves, ...) are visible to a local model. Untested:
how well a 30B model follows a long skill, and the whole skill list is advertised to it. `skill.use` policies can hide the ones you do not want.

## Claude Code itself on a local model (not set up)

Possible through an Anthropic-compatible `/v1/messages` endpoint (`ANTHROPIC_BASE_URL`), but Anthropic's gateway docs state routing Claude Code to
non-Claude models is unsupported, and web search and some beta fields break. Not used here.

## Open questions to settle by testing

Tool-call reliability per model (`SMOKE_TOOLS=1 scripts/smoke_test.sh` first), whether reasoning text from the vLLM parsers shows correctly, and how
long a session can run before compaction hurts. Results go in `docs/glimmer_inkling_notes.md` and here.

## Bake-off status and how to resume (2026-12-20)

Done: Glimmer INT4 build (record `docs/agent_runs/glimmer-20261220-1332/`), Gemma 31B attempt 1 (stuck loop, `...-attempt1-stuck-loop`). Paused by OpenTranscribe's
exclusive window on GPUs 1 and 2 (they post an end note by relay; the runner also stops itself on relay mail, a STOP file `.claude/tmp/STOP`, or a repeated-call loop).

Resume, one model at a time on GPU 0, after the end note and with `nvidia-smi` showing the GPUs free:

```
scripts/run_agent_build.sh gemma31b gemma4-31b/gemma4-31b-qat gemma4 vllm-gemma4-31b-qat 8020 gemma4-31b-qat 0 3
scripts/run_agent_build.sh qwen38 qwen38/qwen38-27b-fp8 qwen vllm-qwen38-fp8 8019 qwen38-27b-fp8 0 3
GLIMMER_GPTQ_MAX_LEN=131072 scripts/run_agent_build.sh glimmer glimmer-gptq/muse-glimmer-gptq glimmer-gptq+glimmer-gptq-draft vllm-glimmer-gptq 8018 muse-glimmer-gptq 0 3
```

A rerun needs a clean repo: `git -C /mnt/nvm/repos/labboard-<tag> reset --hard base && git clean -fd` (the first Glimmer repo already holds that run's commits: tag it
`run1` and reset, or clone it to `labboard-glimmer2`). Each run writes `docs/agent_runs/<tag>-<stamp>/` (events, tokens, churn, gates on a fresh clone, screenshot). The agent
leaves a stack running under the default compose project name; `labboard_gates.sh` and the runner clear it. The Glimmer app from run 1 can be started with
`cd /mnt/nvm/repos/labboard-glimmer && COMPOSE_PROJECT_NAME=labboard-glimmer docker compose up -d` (API docs at http://127.0.0.1:18100/docs; its frontend shows the nginx default page, the known bug).

### Open item: viewing the Glimmer LabBoard from the Mac Studio (2026-12-20)

The stack was healthy and answered on the server (`:18100/health`, `:18100/docs` and `:18101/` all 200; `:18101` serves the nginx default page, see above) but the owner, on a Mac Studio
connected to the server over SSH, could not get `:18101` to load through VS Code port forwarding; an SSH tunnel (`ssh -N -L 18100:127.0.0.1:18100 -L 18101:127.0.0.1:18101 superdave@<server-ip>`,
then `http://127.0.0.1:18101/`) was suggested but its result was not confirmed. Next time: check whether `:18100/docs` loads through the same tunnel (isolates the forwarding from the
frontend), then fix the frontend (`200.html` fallback vs nginx `index index.html`) in a copy of the repo, not in the bake-off repo. The stack is stopped; start it with
`cd /mnt/nvm/repos/labboard-glimmer && COMPOSE_PROJECT_NAME=labboard-glimmer docker compose up -d`.
