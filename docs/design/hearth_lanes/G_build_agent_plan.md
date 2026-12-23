# Lane G: Hearth Build, a home "Claude Code" that turns an idea into a saved, tested, running project

Status: phase 1 (G1, G2) built 2026-12-21 and unit-tested; the live wave (section 10) has not run. Builds on `00_contract.md` (sections 1, 2, 5, 7, 9). Sources read are listed at the end; how it works now is [`docs/HEARTH_BUILD.md`](../../HEARTH_BUILD.md).

## As built (where it differs from the sections below)

- The wrapper is a small relay, not `flock ... timeout ... opencode acp`: Open Terminal runs the same command to discover models, and starts one process per chat message, so the lock and the 2 h limit apply to the ACP `session/prompt` request.
- Home is the Docker volume `hearth_build_home`, not a host folder (no new top-level folder); projects are `/mnt/nvm/repos/hearth-projects`.
- The proxy allows the public web (owner amendment 2), so hook repos are not pre-fetched into the image.
- The internal network also needs `gateway_mode_ipv4: isolated`, or host services answer on the bridge address.
- Skills come from the `skills` key of the system config (`/opt/std/skills`), plus a `~/.claude/skills` link for the paths written in them.
- Hard denials are `tool.use` policies (a project cannot lift them); the `curl | sh` rule cannot be written as one (each part of a pipe is checked alone), so a bare `bash`/`sh` is denied instead. The built-in `build` and `plan` agents are disabled.
- The `open-webui` MCP server is off (G8).
- Approvals need the chat in "Ask" mode: Open WebUI's default "Full access" approves an agent's requests by itself.
- Extra helper `hearth-check` (fresh-clone gate).

**Goal (owner's words, condensed):** from Hearth's coding assistant, give it an idea; an agent (OpenCode on Glimmer) creates and saves a
project, writes the code, sets it up, runs basic tests, gets it started, and keeps it so Claude Code, Codex or OpenCode can build on it later.
Same spirit as the bake-off (`scripts/make_labboard_repo.sh` + `scripts/run_agent_build.sh`), but started from chat, and the family chat
can never run code on the host.

## Owner amendments (2026-12-21, these override the sections below)

1. **Go-ahead:** build phase 1 (G1 image, compose, proxy, config, helpers; G2 configure, docs, backup). Defaults: admin only; commands
   outside the allow list ask for approval.
2. **Internet and live documentation are ON** in OpenCode, both inside the sandbox and in the repo's `opencode/opencode.jsonc`:
   web fetch and web search, so the agent works from current official documentation. Verify the exact keys against the OpenCode docs
   for the pinned version. The sandbox proxy therefore allows the public internet, but still **denies** private, loopback, link-local
   and metadata address ranges (no route to the LAN, the NAS or the host's other services; Glimmer and Open WebUI are the only
   internal targets). `git push`, `gh`, `docker` and `sudo` stay denied. The sandbox holds no secrets, so fetched pages have nothing
   to steal; say in the docs that search queries leave the house (to the search provider) and that web content is untrusted input.
3. **Project store:** `/mnt/nvm/repos/hearth-projects/<slug>` (a repo per project under the owner's repos folder), not a new
   top-level folder.
4. The machine's own key is a new `.env` value (never `HEARTH_API_KEY`); `scripts/hearth_env_init.sh` adds it and the owner reruns it.

## 1. What already exists (the reason the recommendation needs little new code)

Open WebUI v0.14.3 (our fork's base) already runs coding agents inside a **Machine** (an Open Terminal server):
- `backend/open_webui/utils/agents/runner.py:36` maps provider `opencode` to `acp.run`; Open Terminal starts `opencode acp` itself
  (Agent Client Protocol v1). Models show in the picker as `opencode/<provider>/<model>` (`utils/agents/discovery.py get_models`) once a
  saved chat has a machine and a working directory selected.
- Progress: agent steps, commands with output and per-file diffs are shown as cards in the chat; the user can type while it works
  (queued messages steer the agent, `runner.py steer_queued_messages`); agent questions always appear in chat.
- Approvals: OpenCode's `ask` permissions arrive as `session/request_permission` and become Open WebUI approval prompts
  (`utils/agents/acp.py:107`, `output.py approve` → `requires_tool_approval`).
- Access: a machine connection with no `access_grants` is **admin only** (`utils/access_control/__init__.py:160-172`).
- Preview: Open Terminal's full image has its own Chrome; Open WebUI streams that browser view and never opens a machine's ports on its own
  origin (`routers/machines.py:60`, browser routes). A static build can also be saved as an Open WebUI artifact
  (`tools/builtin.py manage_artifact`, op `put` with `source` = a folder on the chat's machine).
- OpenCode itself: `/etc/opencode/opencode.jsonc` is a system config that overrides global and project configs; it loads
  `~/.config/opencode/AGENTS.md` and `instructions` files; discovers skills in `~/.config/opencode/skills`, `~/.claude/skills`,
  `~/.agents/skills` and project `.opencode|.claude|.agents/skills`; custom agents have a `steps` limit; commands can live under the
  `commands` key of any config. Its docs say `shell` runs with the host user's full authority: **the container is the sandbox**.

## 2. Options considered

| | Option | For | Against | Verdict |
|---|---|---|---|---|
| A | **One Open Terminal container ("Hearth Build" machine) with OpenCode, connected to Open WebUI as an admin-only Machine** | Documented, built into our Open WebUI version; chat progress, approvals, steering, file browser, browser preview for free; Open Terminal is MIT; no docker socket anywhere | One shared workspace container (not one per project); no automatic continuation rounds like the bake-off | **Recommended (phase 1)** |
| A2 | Same, but through the Terminals orchestrator (one container per chat or user) | Throwaway container per project | Orchestrator needs the Docker socket; licence "free for personal, non-commercial use", Enterprise licence for organisational production (matters if the repo is shared publicly); one more service | Later, only if per-project containers are wanted |
| A3 | Open WebUI "local machine" (Open Terminal installed into the Open WebUI container) | Zero new containers | The agent would share Open WebUI's container, database and secrets | Rejected |
| B | Small build-job service: chat tool `start_build` → service runs `opencode run --auto` in a throwaway `docker run` per project, like `run_agent_build.sh` | Exact bake-off parity (nudges, loop check, gates, stats), unattended for hours | New service + queue + tool; needs the Docker socket (root on the host) or a host daemon; progress only by polling a tool; duplicates what A gives | Rejected as the main path |
| B2 | Unattended mode inside A: a chat tool or OpenCode command that runs the bake-off loop (`opencode run --auto --format json`, nudges, `agent_progress_check.py`) **inside the sandbox** through Open Terminal's execute API | Bake-off parity with no socket and no new service | Some porting of `run_agent_build.sh` | **Phase 3, optional** |
| C | OpenHands, open-webui/computer, Docker Sandboxes | Mature agent sandboxes | Separate UIs beside Open WebUI; OpenHands drives its sandboxes through the Docker socket | Rejected: Hearth keeps one UI |

## 3. Recommendation and how it works

**Phase 1 (A):** service `hearth-build` (image `hearth-build:<ver>`, built `FROM ghcr.io/open-webui/open-terminal@sha256:<digest>` of the
full `latest` tag, plus OpenCode pinned to the host's version, 2.6.6) on a new internal network. The admin opens a new saved chat, selects
the machine **Hearth Build**, picks `opencode/glimmer/muse-glimmer-gptq` (reasoning `xhigh`, owner rule for coding), and types the idea.
Agent models are listed per machine, so they cannot be wrapped in a workspace preset: the **Hearth Code** preset keeps its chat role, and its
description, system prompt and a suggestion card tell the admin "to have it built for real, start a Hearth Build chat" (Lane C may later add
a one-click "Build it" button in the fork; open decision G9).

**Phase 2:** a separate, admin-run deploy step starts a finished project as a stack under a **rootless Docker** daemon (section 7).
**Phase 3 (optional):** unattended long builds (B2).

## 4. Security (the family chat can never run code on the host)

| Control | Setting | Check (wave) |
|---|---|---|
| Who | Machine connection saved with no `access_grants` (admin only); `OPEN_TERMINAL_AGENTS=opencode`; `ENABLE_TOOL_PERMISSIONS=true` | a `user`-role account sees neither the machine nor `opencode/*` models |
| No host control | No `/var/run/docker.sock`, no `privileged`, `cap_drop: [ALL]` + only the caps Open Terminal's entrypoint needs (found by starting with none), `security_opt: [no-new-privileges:true]`, no `devices`, no GPU | probes in W1 |
| Files | One bind: `${HEARTH_BUILD_HOME:-/mnt/nvm/hearth-build}/home` → `/home/user` (rw). Read-only: `/opt/std` (baked in, section 6) and `/etc/opencode/opencode.jsonc`. No NAS path, no repo checkout, no `.env` | `ls /mnt /var/run`, `mount` |
| Secrets | Env holds only `OPEN_TERMINAL_API_KEY` (opens this same container, nothing else); never `HEARTH_API_KEY`, `WEBUI_SECRET_KEY`, HF tokens; Glimmer needs no key | `env` in W1 |
| Network | `hearth_build` network `internal: true`. Members: `hearth-build`, `open-webui` (it must reach the machine), `vllm-glimmer-gptq` (second network, alias `glimmer`), `hearth-build-egress` (Squid, `ubuntu/squid` pinned by digest, also on an outbound bridge). Squid allowlist `dstdomain`: pypi.org, files.pythonhosted.org, registry.npmjs.org, deb.debian.org, security.debian.org (GitHub only if G2 says so). `HTTP(S)_PROXY` set in the container; OpenCode honours them; `NO_PROXY=glimmer,open-webui` | `curl example.com` fails, `pip download` works, `hearth-gateway`, host gateway and LAN addresses unreachable |
| Resources | `cpus: 8`, `mem_limit: 16g`, `pids_limit: 4096`, `ulimits.nofile 65536`; disk: the bind sits on `/mnt/nvm`, `scripts/hearth.sh status` warns past 50 GB | memory hog is killed inside, host fine |
| Agent rules | System config `/etc/opencode/opencode.jsonc` (cannot be relaxed by a project file): only provider `glimmer` allowed, websearch denied, `share` off, `update: disable`; permissions: `read`/`edit` in the workspace allow, `external_directory` deny except `/opt/std/*` read, `*.env*` read deny, shell allowlist (git without push, python, pip, uv, npm, npx, node, pytest, ruff, mypy, pre-commit, make, ls, cat, rg, sed, mkdir, the `hearth-*` helpers) allow, `git push *`, `gh *`, `docker *`, `ssh *`, `scp *`, `sudo *`, `su *`, `curl * \| *sh` deny, everything else `ask` (an approval in chat) | a non-allowlisted command shows an approval; `git push` is refused |
| Limits | Custom primary agent `hearth-build` with `steps: 400`; `OPEN_TERMINAL_OPENCODE_COMMAND=/usr/local/bin/hearth-opencode-acp`, a wrapper `flock -n /home/user/.agent.lock timeout --signal=TERM ${HEARTH_BUILD_MAX_S:-7200} opencode acp` (one agent at a time, 2 h wall clock; the lane checks whether one `opencode acp` process lives per turn or per session and words the limit to match) | W4 |
| Stronger isolation | gVisor (`runtime: runsc`) as an option for the owner (host install needed) | G6 |

Open WebUI also offers HTTP-MCP agents an `open-webui` MCP server with the user's rights; the lane checks whether OpenCode takes it and,
if so, whether to keep it (G8). OpenCode cannot reach the internet except through Squid, so its models.dev and update checks simply fail.

## 5. Project store: saved, reopened, changed, handed off

- **Where:** one git repo per project at `/home/user/projects/<slug>` = host `${HEARTH_BUILD_HOME}/home/projects/<slug>` on `/mnt/nvm`
  (fast, not the NAS; G1). The container runs as UID 1000, so the owner, Claude Code and Codex on the host can work in the same folder.
- **New project:** `hearth-new-project <slug> "<idea>"` (shell script in the image, the sandbox twin of `make_labboard_repo.sh`; OpenCode
  command `/new-project` calls it): `git init -b main`; `AGENTS.md` from `hearth/build/template/AGENTS.md.tmpl` (idea, stack, how to set up,
  test, run, status, rules pointer to `/opt/std`), `CLAUDE.md` as a symlink to it (Claude Code and Codex read the same file), `docs/PLAN.md`
  (the agent fills it before code, as in the LabBoard pilot), `docs/PROGRESS.md`, `.gitignore`, `scripts/setup.sh`, `scripts/check.sh`,
  `scripts/run.sh`; then the `repo-bootstrap` skill's `bootstrap_repo.py` for hooks and guards; first commit; tag `base`.
- **Default checks every project gets** (`scripts/check.sh`, also the pre-commit set from the kit): hooks (gitleaks, conventional commits,
  ruff + ruff format + mypy + bandit for Python, prettier + eslint + svelte-check for Svelte, shellcheck + shfmt, hadolint and the docker
  rules for Dockerfiles, markdownlint); `pytest -v` with at least one test per endpoint and per service function; `npm run check` +
  `npm run build`; a **fresh-clone gate** (clone the committed state to `/tmp`, run `scripts/setup.sh` and `scripts/check.sh` there, as
  `labboard_gates.sh` does); a page check with `screenshot.sh`/`dump_dom.sh` from `opencode/labboard_tools/` (a 200 is not a verified
  page). The agent is done only when `check.sh` passes on the fresh clone and `docs/PROGRESS.md` says so; otherwise it writes what failed.
- **List and reopen from chat:** `hearth-projects` (command `/projects`) prints slug, last commit, status line of `PROGRESS.md`. Reopen = a
  new saved chat on Hearth Build, "Choose working directory" → `/home/user/projects/<slug>` (an agent chat keeps its folder for its life).
- **Change requests:** the agent reads `AGENTS.md`, `PROGRESS.md` and `git log`, works on `change/<yyyymmdd>-<topic>`, runs `check.sh`,
  merges with `--no-ff` (owner rule, never squash), updates `PROGRESS.md`. Command `/change <request>` wraps this.
- **Hand-off:** `AGENTS.md` + `docs/PLAN.md` + `docs/PROGRESS.md` + conventional-commit history are the hand-off; command `/handoff` refreshes
  them and commits. Promotion to a normal repo is the owner's `git clone ${HEARTH_BUILD_HOME}/home/projects/<slug> /mnt/nvm/repos/<slug>`
  (a GitHub remote only by the owner; the sandbox never pushes).
- **Getting the result:** the repo on disk; a zip through Open WebUI's machine file browser; the live preview in the machine's browser; for
  static front ends an Open WebUI artifact; a stack through phase 2.
- **Backup:** host user timer `hearth-build-backup` (systemd `--user`, nightly): `git bundle create --all` per project into
  `${HEARTH_DATA}/build-backups/<slug>/<date>.bundle`, keep 14; the sandbox never sees the NAS.

## 6. Owner's skills and standards inside the sandbox (copied, read-only, no private data)

`scripts/hearth_build_std.sh` exports `/mnt/nvm/repos/claude-setup` at a pinned commit with `git archive` (committed files only, so no
local state), keeps an allowlist, scans the result with gitleaks and the public-repo LAN-IP/email hook, and writes it to
`hearth/build/std/` (git-ignored); the Dockerfile copies it to `/opt/std` (root-owned, read-only). Kept: `standards/`, `rules/`,
`templates/`, `scripts/bootstrap_repo.py`, `scripts/kit.py`, `scripts/guards/`, the skills below. Dropped: `setup/` (machine list, host
notes), `docs/`, `tests/`, `codex/` (used only as the model for the global file). The sandbox global instructions
`hearth/build/AGENTS.global.md` (adapted from `claude-setup/codex/AGENTS.md`, already tool-neutral) go in the system config's
`instructions` as `/opt/std/AGENTS.global.md`; it says `STD=/opt/std`, no push/gh/docker, the project-store rules of section 5.
Skills are seen by OpenCode at `/home/user/.config/opencode/skills` (a read-only bind of `/opt/std/skills` there, or a copy at start; the lane
picks the one OpenCode discovers and records it). Pre-commit hook repos come from GitHub, so the image pre-fetches them
(`pre-commit install-hooks` on the kit's full config, `PRE_COMMIT_HOME` copied into the user cache on first start) unless G2 allows GitHub.

| Skill | In the sandbox | Change needed |
|---|---|---|
| docs-vs-code, env-audit, migration-safety, ratchet-guards, test-integrity-guards, smart-commit | as is | none (smart-commit's `disable-model-invocation` may be ignored by OpenCode; it is harmless) |
| repo-bootstrap | yes, core of `/new-project` | `STD` is computed from `~/.claude/skills/...`; the global file overrides it to `/opt/std`; pip/npm through Squid |
| docker-dev | reading only | no Docker in the sandbox: compose work is written and linted, started only by phase 2; GPU sections do not apply |
| codebase-audit | yes, trimmed | drop its `gh` steps; its subagent fan-out maps to OpenCode subagents (check it works on Glimmer) |
| supply-chain-gate | later | Trivy needs its database download and images; runs in phase 2 on the host |
| release-round, universal-release, repo-modernize, repo-cleanup, plan-gist | no | tag/push/`gh`/Docker Hub/gists or host paths; owner-side work |
| lane-waves | no | multi-agent worktrees; one agent per sandbox |
| memory-dream | no | Claude memory files, private |
| archify, AWS skills (in `~/.claude/skills`, not in claude-setup) | no | not part of the kit; cloud or unrelated (G7) |

## 7. Starting a project as a stack (phase 2, admin only, never from the family chat)

- One-time owner setup (sudo, the owner runs it): user `hearth-apps`, rootless Docker for it per Docker's rootless guide (data-root on
  `/mnt/nvm`, not NFS; overlay2 needs kernel ≥ 5.11, this host has 6.8), `loginctl enable-linger`. Its socket is not the main daemon's.
- `scripts/hearth_app.sh deploy|stop|status|logs|remove <slug> [--commit <sha>] [--lan]`, run by the admin on the host: clones the
  approved commit into `/mnt/nvm/hearth-apps/<slug>`, runs `docker compose config --format json` and `scripts/hearth_app_check.py` on it
  (refuses `privileged`, `cap_add`, `devices`, GPU requests, `network_mode`/`pid`/`ipc: host`, docker socket or any bind outside the project
  folder, published ports other than the allocated one; conftest + Rego was considered, one small checker over compose's own normalised
  JSON is less to install), then `DOCKER_HOST=unix:///run/user/<uid>/docker.sock docker compose -p happ-<slug> up -d --build`.
- Ports: one per app from 18200-18299, recorded in `/mnt/nvm/hearth-apps/ports.json`; bound to `127.0.0.1` by default, to the LAN address
  only with `--lan` (G5). Generated apps have no login unless asked for, so LAN exposure is a per-app owner choice.
- Later option: the `hearth_switchboard` tool lists running apps and their URLs (read-only status) for the family.

## 8. GPU and queue

No new GPU use: the agent calls the always-on Glimmer (GPU 0) through `glimmer:8000/v1`; nothing in the sandbox or in deployed apps gets a
GPU. One agent at a time (the `flock` wrapper); Glimmer's `--max-num-seqs` slots and chunked prefill share it with family chat (contract
section 7; the wave measures chat latency during a build). If OpenTranscribe needs GPU 0 and the yield watchdog stops Glimmer, the agent
turn fails with a connection error and is resumed later from `PROGRESS.md`. OpenCode `limit.context` equals the server max-model-len of the
active profile (262144 one-card, 131072 two-card), rendered into `/etc/opencode/opencode.jsonc` by `scripts/hearth_render.py`.

## 9. Files

| Path | What | Phase |
|---|---|---|
| `compose/hearth-build.yaml` | `hearth-build`, `hearth-build-egress`, network `hearth_build` (internal), extra network for `open-webui` and `vllm-glimmer-gptq` | 1 |
| `hearth/build/Dockerfile` | FROM open-terminal digest; OpenCode pinned; helpers; pre-fetched pre-commit hooks; `/opt/std` | 1 |
| `hearth/build/opencode.system.jsonc.tmpl` | system config (provider, policies, permissions, agent `hearth-build`, commands `new-project`, `projects`, `change`, `check`, `handoff`) | 1 |
| `hearth/build/bin/hearth-{new-project,projects,opencode-acp}` | helpers in the image | 1 |
| `hearth/build/template/` | `AGENTS.md.tmpl`, `docs/PLAN.md`, `docs/PROGRESS.md`, `scripts/{setup,check,run}.sh`, `.gitignore` | 1 |
| `hearth/build/AGENTS.global.md`, `hearth/build/squid.conf` | sandbox global rules; egress allowlist | 1 |
| `scripts/hearth_build_std.sh` | export of the owner's kit (section 6) | 1 |
| `scripts/hearth.sh` (`build-sandbox up/down/status`), `scripts/hearth_render.py`, `scripts/hearth_configure.py` (machine connection, `ENABLE_TOOL_PERMISSIONS`), `hearth/webui/models/hearth-code.json` (pointer text) | edits | 1 |
| `systemd/hearth-build-backup.{service,timer}` + `scripts/hearth_build_backup.sh` | nightly bundles | 1 |
| `scripts/hearth_app.sh`, `scripts/hearth_app_check.py` | deploy step | 2 |
| `docs/HEARTH_BUILD.md` | how to use, security model, skills table | 1, 2 |
| `tests/hearth/unit/test_app_check.py`, `test_build_std_export.py`, `test_build_helpers.py`; `tests/hearth/wave/test_build_sandbox.py` | tests | 1, 2 |

## 10. Test plan

Lane (light): red-then-green unit tests: compose checker against fixtures (each forbidden key, a clean app); kit export contains no
`setup/`, no LAN IP or e-mail, every kept skill has a `description`; `hearth-new-project` in a temp dir makes a repo whose `check.sh`
passes; template `AGENTS.md` renders; shellcheck, ruff, mypy.
Wave (coordinator, GPU 0 with Glimmer up):
- W1 isolation, from a shell inside `hearth-build`: no docker socket, no `/mnt/nas`, no secrets in `env`, `example.com` and
  `hearth-gateway` and the host's LAN address unreachable, `pip download requests` works through Squid, memory hog killed inside.
- W2 access: a family account cannot see the machine or the agent models; the admin can.
- W3 end to end: idea "a chore tracker for the family: FastAPI + SQLite + SvelteKit, with tests" → repo saved, `PLAN.md` first, code,
  `check.sh` green on a fresh clone, preview visible in the machine browser, cards and one approval shown in chat, `git push` refused.
- W4 limits: wrapper limit set to 120 s ends the turn with a clear message; a second agent chat is refused while one runs; `steps` cap ends
  with a summary.
- W5 follow-up and hand-off: a second chat asks for a change; branch, merge `--no-ff`, `PROGRESS.md` updated; Claude Code on the host opens
  the folder and its `CLAUDE.md` link loads `AGENTS.md`.
- W6 chat latency while the agent runs (contract item); W7 nightly backup bundle restores with `git clone`.
- W8 (phase 2): deploy under rootless Docker, app answers on `127.0.0.1:182xx`, a crafted bad compose file is refused, `stop` frees the port.

## 11. Effort (lanes per `lane-waves`)

| Lane | Scope | Model | Size |
|---|---|---|---|
| G1 | image, compose overlay, Squid, system config, helpers, template, kit export | Sonnet, medium | about 1 day |
| G2 | configure script, render, preset text, backup timer, `HEARTH_BUILD.md` | Sonnet, medium | half a day |
| Wave 1 | W1-W7 + Opus security review of the overlay and permissions | Opus review | half a day + 2-3 h of GPU 0 |
| G3 | phase 2 deploy step and checker (after the owner's rootless setup) | Sonnet, medium | about 1 day + W8 |
| G4 | phase 3 unattended mode (B2), only if asked | Sonnet | about 1 day |

## 12. Open decisions for the owner

- **G1** workspace on `/mnt/nvm/hearth-build` (recommended) or under `HEARTH_DATA` on the NAS.
- **G2** egress: PyPI + npm + Debian only (recommended), add GitHub (needed for live pre-commit hook updates), or fully offline.
- **G3** who may build: admin only (recommended) or a "builders" group.
- **G4** approvals: allowlisted commands run, the rest asks (recommended), or Open WebUI Auto with an Auto engine.
- **G5** phase 2: create `hearth-apps` with rootless Docker (owner runs the sudo steps); apps on 127.0.0.1 by default, LAN per app.
- **G6** gVisor runtime for the sandbox (stronger, host install) or plain runc with the limits above.
- **G7** skills: the allowlist in section 6; add any others (archify, AWS) later.
- **G8** keep or turn off the `open-webui` MCP server for the agent.
- **G9** a "Build it" button from Hearth Code (fork change, Lane C) or the documented two-step start; limits 2 h / 400 steps OK; want phase 3.

Sources read: Open WebUI v0.14.3 source (paths above; `routers/machines.py`, `routers/templates.py`, `utils/machines/__init__.py`,
`utils/tools.py get_machine_tools`, `utils/agents/{runner,acp,output,discovery}.py`, `tools/builtin.py manage_artifact`,
`utils/access_control/__init__.py`, `config.py` 379-382 and 2373-2375); docs.openwebui.com `features/open-terminal/agents/`,
`features/open-terminal/terminals.md`, `getting-started/quick-start/connect-an-agent/opencode`; github.com/open-webui/open-terminal
(README: images, `OPEN_TERMINAL_OPENCODE_COMMAND`, `OPEN_TERMINAL_AGENTS`, MIT) and github.com/open-webui/terminals (licence, Docker
backend); opencode.ai/docs `cli/commands`, `permissions`, `build/api`, `network`, `config`, `rules`, `skills`, `agents`, `commands`;
docs.docker.com `engine/security/rootless` (limits; `dind-rootless` needs `--privileged`); docs.openhands.dev sandboxes (Docker sandbox);
this repo: `scripts/run_agent_build.sh`, `scripts/make_labboard_repo.sh`, `scripts/labboard_gates.sh`, `opencode/opencode.jsonc`,
`docs/serving_for_coding_agents.md`, `00_contract.md`, `compose/hearth*.yaml`, `hearth/webui/`; `/mnt/nvm/repos/claude-setup`
(`skills/`, `codex/AGENTS.md`, `templates/pre-commit/`, `scripts/`). Not verified on paper (lane checks): Open Terminal's user and needed
caps, `opencode acp` process lifetime, whether OpenCode reads the read-only skills bind, whether ACP passes `/commands`.
