# The local coding-agent bake-off

## Status (2026-12-20): paused, Glimmer is the reference

The owner paused the bake-off after the first full build and moved on to the Open WebUI stack ("Hearth", `design/image_video_chat_plan.md`). What happened:

| Run | Outcome |
|---|---|
| Glimmer 1.5 INT4, effort `high` | **Finished in 46 minutes**: 7 commits, 9,633 lines, 126 backend tests, fresh-clone gates 14/15 (mypy failed on a test-helper module path), acceptance 21/23, working app with dark mode and a 9/9 walkthrough. The reference result. |
| Gemma 4 31B, v1 prompt, three attempts | Looped (452 identical `read` calls) before the context limit was matched to the server; no code. |
| Gemma 4 31B, v2, thinking off | Wrote a plan and about 50 files, then the runner's stall check (a bug, since fixed) ended it at 23 minutes. A dead end: thinking is needed. |
| Gemma 4 31B, v2, thinking on | Stopped by the owner at 42 minutes: only the plan committed, backend half written and uncommitted. It is not looping, but generates about 31 tok/s against Glimmer's 121 and needed far longer. |
| Qwen3.8-27B FP8 and INT4, Glimmer at `xhigh`, Qwen4-35B-A3B INT4 | Set up (repos, layers, queue) but **not run**. |

Resume them later with `scripts/run_bakeoff_queue.sh` (finished runs are skipped); the prepared repos are `/mnt/nvm/repos/labboard2-<tag>`.

Lessons that carried over to the serving docs: match the agent's context limit to the server, check KV capacity for a single request (not the pool), use the model's tool chat template, run with thinking on, and let the runner continue an agent that ends its turn early.

## What this experiment is

Question: **can a model that fits on one 48 GB RTX A6000 build a complete, working, good-looking web application on its own?**

Each model gets the same job through the same agent (OpenCode) with no human help: build **LabBoard**, a project and task board for a
home lab (SvelteKit frontend, FastAPI backend, PostgreSQL, Docker compose, usable from other machines on the LAN). We record how long it
takes, how many tokens it uses, how much it has to be pushed, how much of its code it throws away, and whether the result works. The
output is a repository per model and one comparison report.

Results: [`bakeoff_report.md`](bakeoff_report.md) (generated; summary table at the top, walkthrough GIFs and screenshots per model).

## The job (identical for every model)

| File | What it is |
|---|---|
| [`design/labboard2_oneshot_prompt.txt`](design/labboard2_oneshot_prompt.txt) | the prompt: 8 steps (plan, database, API, containers, frontend, intake form, verify the UI with screenshots, README and progress log) |
| [`design/labboard2_SPEC.md`](design/labboard2_SPEC.md) | the product: domain, database rules, exact API contract, pages and their `data-testid` names, colour tokens, containers and LAN access, tests |
| [`design/labboard2_AGENTS.md`](design/labboard2_AGENTS.md) | the agent's standing instructions (standards, "never claim what you did not run") |
| `~/.claude/rules/*.md` (copied into each repo's `docs/standards/`) | the engineering standards: Python, API, database, Svelte, Docker, shell, security |

The first version of the prompt (v1) produced a black-and-white app, so v2 spells out the design system, the pages and the tests.

## The models and their settings

Every build runs on **GPU 0 only** (RTX A6000 48 GB), one build at a time, through vLLM in Docker, weights read-only from the NAS.
Reasoning rule: each model runs with the strongest reasoning it offers (Glimmer `xhigh`; Qwen and Gemma thinking on; they have no levels).
The OpenCode context limit equals the server's `max-model-len` (a mismatch makes OpenCode compact the conversation every step).

| Run tag | Model | Format | Layer (`scripts/stack.sh <layer>`) | Port | Context | Seqs |
|---|---|---|---|---|---|---|
| `glimmer-xhigh` | Muse Glimmer 1.5 30B (Meta), community GPTQ + Meta's drafter | INT4 | `glimmer-gptq+glimmer-gptq-draft` | 8018 | 131072 | 16 |
| `gemma31b-think` | Gemma 4 31B (Google) | QAT INT4 | `gemma4` | 8020 | 47104 | 1 |
| `qwen38` | Qwen3.8-27B (Qwen) | FP8 (official) | `qwen` | 8019 | 131072 | 4 |
| `qwen38-int4` | Qwen3.8-27B, RedHatAI build | INT4 | `qwen-int4` | 8022 | 131072 | 4 |
| `qwen4` | Qwen4-35B-A3B, community AWQ, official `qwen4` vLLM image | INT4 | `qwen4` | 8023 | 65536 | 4 |

Why the settings differ: they are what fits one card for that model (Gemma 31B holds only ~48k tokens of KV cache for one request on
one A6000; fp8 KV cache is refused on Ampere). Every run saves its exact settings in its run folder (`settings.json`: image digest, vLLM
version and flags, reasoning and sampling, context limit). Details and the reasoning behind each flag:
[`serving_for_coding_agents.md`](serving_for_coding_agents.md).

Earlier runs kept as data: Glimmer at effort `high` (first v2 run), Gemma 31B with thinking off (a dead end, also cut short by a runner
bug), Gemma 31B v1 attempts that looped (`agent_runs/gemma31b-*`).

## How a build runs

`scripts/run_bakeoff_queue.sh` runs the builds in order. For each one `scripts/run_agent_build.sh` does:

1. check that GPU 0 is free and no relay mail is waiting (OpenTranscribe has priority; the run stops itself if that changes);
2. start the model server, wait until healthy, check it can call a tool;
3. snapshot the server's token counters (`before.json`);
4. run `opencode run --standalone --auto` on the repo at idle CPU/IO priority, with a time limit;
   if the agent ends its turn before step 8 (committed `README.md` and `docs/PROGRESS.md`) the same session is continued with a fixed
   nudge, up to 12 times; a stuck loop (same tool call repeated) or a round with no file changes ends the run;
5. snapshot the counters again, compute churn from git (`report.json`), save OpenCode's own stats (`opencode_stats.json`);
6. run the independent gates on a **fresh clone** (never the agent's working copy): compose up, health, OpenAPI, frontend serves the real
   app, ruff, ruff format, mypy, pytest, `npm run check`, `npm run build`, then 23 acceptance checks (`scripts/labboard_acceptance.py`:
   API contract, test ids in headless Chromium, colour test on screenshots, seed idempotence);
7. tear everything down; `scripts/capture_run_settings.py` saves the settings.

Afterwards `scripts/make_tours.sh` brings each finished app up from a clone and `scripts/app_tour.py` walks through it
(dashboard, board, task, notes, intake with validation errors, dark mode, phone width) into screenshots and an animated GIF.
`python3 -I scripts/bakeoff_report.py` rebuilds the report.

## What is measured

| Metric | Source |
|---|---|
| Time to complete | `report.json` wall seconds (includes nudged rounds) |
| Tokens: prompt (mostly cached), output, reasoning | vLLM `/metrics` before/after and `opencode_stats.json` |
| Effort: nudges, tool calls, failed tool calls, requests | `nudges.txt`, `opencode_stats.json` |
| Churn: lines added/deleted, files rewritten, commits, tests | git, `report.json` |
| Does it work: gates and the 23 acceptance checks | `gates.txt`, `acceptance/` |
| Does it look right: screenshots and the walkthrough GIF | `acceptance/*.png`, `tour/` |

## Rules this experiment lives by

- OpenTranscribe has priority on the machine. Builds use GPU 0 only and stop on relay mail, on `.claude/tmp/STOP`, or when GPU 0 is taken.
- Nothing leaves the machine: OpenCode is configured with local providers only (`share` disabled, web search switched off in the
  bake-off repo by `make_labboard_repo.sh`, git push, `gh` and docker stop/rm/run denied). Results are not published anywhere without asking.
- Third-party quantizations are vetted before use (tensor names and shapes against the official weights, code files diffed against the
  official ones, then behaviour). Notes: `glimmer_inkling_notes.md` section 4.
- No weakening of gates to get a green result; a failed gate is reported as failed.

## Internet and package documentation

The agent is offline for documentation on purpose: OpenCode's web search is off in the bake-off repo (it is on in
`opencode/opencode.jsonc` for daily use) so every model gets the same information, and nothing about the home network goes out. The shell still has network access, so `pip install`, `npm ci` and image pulls work (they have to).
A second round "with documentation access" is possible: OpenCode's v2 `permissions` take a `webfetch` rule whose resource is the URL, so
a short allow-list of documentation sites (for example FastAPI, SQLAlchemy, Alembic, Svelte/SvelteKit, Vite, Vitest, PyPI and npm
package pages) can be allowed while everything else stays denied. It is not enabled for the current round because it changes the
conditions between models; it would be a separate, labelled round.

## Reproduce or extend

```bash
scripts/make_labboard_repo.sh <tag> <provider/model>      # new empty repo /mnt/nvm/repos/labboard2-<tag> from the spec
scripts/run_bakeoff_queue.sh [tag ...]                    # run the queue (edit the entries list to add a model)
scripts/make_tours.sh                                     # walkthrough GIFs of finished builds
python3 -I scripts/bakeoff_report.py                      # rebuild docs/bakeoff_report.md
```

A new model needs a compose layer (`compose/<layer>.yaml`), a provider in `opencode/opencode.jsonc` (context limit = server
max length, sampling from the model card, reasoning setting) and a line in the queue. Use `scripts/tool_loop_probe.py` first to check
the server side (tool calls, growing prompt) before spending an hour on a build.

## Files and where they live

- Code each model wrote: `/mnt/nvm/repos/labboard2-<tag>/` (own git history, tag `base` = empty start).
- Run data: `docs/agent_runs/labboard2-<tag>-<stamp>/` (report, gates, acceptance, settings, screenshots, tour are committed; the raw `events.jsonl`, `agent.err` and `server.container.log` stay on this machine only, because tool output can hold personal details).
- Weights, cards and licences: `/mnt/nas/ai/models/` (index in its `README.md`; inventory in [`model_inventory.md`](model_inventory.md)).
- Model tests (speed, labeling, video): [`glimmer_inkling_notes.md`](glimmer_inkling_notes.md), `test_results/`.
- Which model for which job: [`MODEL_GUIDE.md`](MODEL_GUIDE.md).
