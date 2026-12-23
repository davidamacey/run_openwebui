# Hearth Build: the household's coding agent

Give it an idea in a chat; an agent (OpenCode on Glimmer) makes a project, plans it, writes and tests the code, commits it, and leaves it so Claude Code, Codex or OpenCode can carry on. It works inside one sandbox container that Open WebUI calls a **Machine**. Only the admin can see it.

It needs the local model: set `HEARTH_LOCAL_CHAT=1` in `.env` (Glimmer takes about 30 GB of its GPU). `build-sandbox up` refuses without it.

Status: phase 1 built and unit-tested; **not yet run as containers** (see [What is not verified](#what-is-not-verified)). Starting a finished project as a running stack is phase 2.

## Bring it up

```bash
scripts/hearth_env_init.sh <lan-address>      # once: adds HEARTH_BUILD_KEY to .env (other keys are kept)
scripts/hearth.sh build-sandbox build         # exports the kit into hearth/build/std/ and builds hearth-build
scripts/hearth.sh build-sandbox up            # starts the sandbox and the proxy; recreates open-webui and Glimmer
scripts/hearth.sh configure --only machine    # registers the Machine (admin only) and switches tool permissions on
```

`build-sandbox up` recreates `open-webui` and `vllm-glimmer-gptq` once, because both join the sandbox's network. From then on `scripts/hearth.sh up` and `down` include the layer by themselves (as long as `HEARTH_BUILD_KEY` is in `.env`). `scripts/hearth.sh build-sandbox status` shows the two containers and the size of the projects folder (a warning above 50 GB, `HEARTH_BUILD_WARN_GB`); `build-sandbox down` stops only the sandbox and the proxy.

The host account that runs this must be uid 1000: the sandbox user is uid 1000 and writes the projects folder.

## Use it

1. Sign in as the admin, start a **new saved chat**.
2. Select the machine **Hearth Build** and a working directory (`/home/user/projects` for a new project, or a project's folder to work on it again; a chat keeps its folder).
3. Pick the model `opencode/glimmer/muse-glimmer-gptq` (it runs at `xhigh`). Leave the reasoning-effort control at its default: OpenCode offers `low`, `medium`, `high` and `default` there, and `default` is the configured `xhigh`.
4. In the chat's **+** menu set the tool permission to **Ask**. See [Approvals](#approvals): in "Full access" nothing asks.
5. Type the idea.

| Command | What it does |
|---|---|
| `/new-project <idea>` | Creates the project, writes `docs/PLAN.md`, builds, checks, records progress |
| `/projects` | Lists the saved projects with last commit and status |
| `/change <request>` | A change on its own branch, checked, merged with `--no-ff` |
| `/check` | Runs every check on a fresh clone |
| `/handoff` | Brings `AGENTS.md`, plan and progress up to date and commits |

The commands are OpenCode's. Open WebUI's own `/` menu may get in the way; saying the same thing in plain words works too, because the agent's global instructions carry the same steps.

One agent turn runs at a time: a second chat is told the machine is busy. A turn is stopped after 2 hours (`HEARTH_BUILD_MAX_S`) or 400 model steps; committed work and `docs/PROGRESS.md` stay, so say "continue". If Glimmer stops (GPU priority), the turn fails and can be resumed the same way.

## Where the work is, and handing it on

- One git repo per project in `/mnt/nvm/repos/hearth-projects/<slug>` (`HEARTH_BUILD_PROJECTS`), `/home/user/projects/<slug>` inside.
- Each has `AGENTS.md` (with `CLAUDE.md` as a link to it), `docs/PLAN.md`, `docs/PROGRESS.md`, `scripts/{setup,check,run}.sh`, the kit's hooks and guards, and a tag `base`.
- The sandbox's home (sessions, package caches) is the Docker volume `hearth_build_home`. It can be thrown away.
- Downloads: the machine's file browser can zip a project; a static front end can be saved as an Open WebUI artifact.

**Treat a project as untrusted until you have read it.** The agent wrote every file in it, including `.git/config`, `.git/hooks` and any `.claude/` settings, and those run on the host if you run `git` or a coding agent *inside that folder*. Take it over with a clone, which copies the commits and none of those:

```bash
git clone /mnt/nvm/repos/hearth-projects/<slug> /mnt/nvm/repos/<slug>
```

Then read it before you let Claude Code or Codex loose in it. A GitHub remote and a push are yours to do; the sandbox does neither.

## Security model

The family chat never runs code on the host. The agent runs code, but only the admin can talk to it, and only inside the sandbox.

| Control | What is set | Where |
|---|---|---|
| Who | Machine saved with no access grants: admin only. No tunnel back into Open WebUI, so the agent gets none of the chat's tools, connectors or files | `scripts/hearth_configure.py` |
| Host | No Docker socket, not privileged, no devices or GPU, `cap_drop: ALL`, `no-new-privileges`, `sudo` removed from the image | `compose/hearth-build.yaml`, `hearth/build/Dockerfile` |
| Files | The projects folder, the sandbox's own home volume, and the system config read-only. No NAS path, no repo checkout, no `.env` | `compose/hearth-build.yaml` |
| Secrets | Only the machine's own key, which opens only this container. Glimmer needs none | `compose/hearth-build.yaml` |
| Network | Internal Docker network with no host address on it (`gateway_mode_ipv4: isolated`). Inside it: Open WebUI and Glimmer. Everything else through the proxy | `compose/hearth-build.yaml` |
| Proxy | Public web on ports 80 and 443. Refuses private, loopback, link-local, metadata, carrier-NAT and other special ranges, also when a public name resolves to one | `hearth/build/squid.conf` |
| Hard denials | `git push`, `gh`, `docker`, `sudo`, `su`, `ssh`, `scp`, a shell fed from a pipe, reading `.env` files, MCP servers, other model and search providers. A project's own config cannot lift them | `policies` in `hearth/build/opencode.system.jsonc.tmpl` |
| Push | git rewrites every remote address for pushing to one that does not exist | `hearth/build/gitconfig` |
| Limits | 8 CPUs, 16 GB, 4096 processes; one turn at a time; 2 hours and 400 steps per turn | compose, `hearth/build/bin/hearth-opencode-acp` |

The boundary is the container and the network. The command allow list is **not** a security boundary: `python` or `npm` can run anything, so the allow list only decides what asks first, and the hard denials stop the agent's honest attempts, not a determined program. There is nothing in the sandbox to steal and no way from it to the house network, which is what matters.

Open WebUI is reachable from the sandbox on its normal port, as it must connect to the machine. The sandbox has no login for it.

### Approvals

Commands outside the allow list, such as `rm`, `curl`, `chmod` or `apt-get`, are sent to Open WebUI as a permission request. What happens then depends on the chat's **tool permission** mode:

- **Ask**: the chat shows the request and waits for you.
- **Full access** (Open WebUI's default): Open WebUI approves it by itself.

`configure` switches the permission modes on but cannot choose one for you: the mode is per chat, falling back to your own user setting, and the server has no per-model or per-machine default that the chat page does not override. Choosing **Ask** once is remembered as your default for new chats, including ordinary Hearth chats, whose tool calls then ask too.

### Web search and web fetch

Both are on, so the agent works from current official documentation. Know what that means:

- Search queries go to Exa's public service (`https://mcp.exa.ai/mcp`, no key, rate limited) and fetched pages to their sites, from the house's own address.
- Web pages are untrusted input. A page can try to steer the agent; the sandbox holds no secrets and reaches nothing private, so the damage is limited to the projects folder and what the agent writes there. Read what it built.
- To use another search provider, change `websearch.provider` and the `websearch.use` policy together; to turn it off, set `"websearch": false`.

The repo's own [`opencode/opencode.jsonc`](../opencode/opencode.jsonc) (OpenCode on the host) has web search and fetch on too. That includes unattended bake-off runs (`scripts/run_agent_build.sh`), which earlier had no web search, so their results are not directly comparable with older ones.

## The owner's standards and skills inside

`scripts/hearth_build_std.sh` exports `claude-setup` at a pinned commit (committed files only, an allow list, refused if it holds a LAN address or an e-mail; gitleaks runs in the image build) to `/opt/std`, read-only. To move to a newer kit, change the pinned commit in that script and rebuild.

| Skill | In the sandbox | Note |
|---|---|---|
| docs-vs-code, env-audit, migration-safety, ratchet-guards, test-integrity-guards, smart-commit | yes | as they are |
| repo-bootstrap | yes | the core of `/new-project` |
| docker-dev | reading only | no Docker in the sandbox |
| codebase-audit | yes, trimmed | the issue-filing reference is left out (no `gh`) |
| release-round, universal-release, repo-modernize, repo-cleanup, plan-gist, supply-chain-gate | no | release, push or host work |
| lane-waves, memory-dream | no | many agents, or private files |

Global rules for the agent: [`hearth/build/AGENTS.global.md`](../hearth/build/AGENTS.global.md). OpenCode finds the skills through the `skills` key of the system config; `~/.claude/skills` inside the sandbox is a link to the same folder so the paths written in the skills work.

## Backups

`scripts/hearth_build_backup.sh` bundles every project that has a commit into `${HEARTH_DATA}/build-backups/<slug>/<date>.bundle` and keeps 14. It runs no hooks from the projects and follows no links out of the folder. Restore with `git clone <bundle> <folder>`. It is **not** scheduled until you install the timer:

```bash
systemctl --user link /mnt/nvm/repos/run_openwebui/systemd/hearth-build-backup.service \
    /mnt/nvm/repos/run_openwebui/systemd/hearth-build-backup.timer
systemctl --user daemon-reload
systemctl --user enable --now hearth-build-backup.timer
loginctl enable-linger "$USER"   # so it runs while you are logged out
```

## Checking the sandbox

From the host, once it is up (replace `<lan-address>` with this server's address):

```bash
docker exec hearth-build bash -c 'id; ls /var/run/docker.sock /mnt; sudo -n true; env | cut -d= -f1'
docker exec hearth-build bash -c 'curl -sS -o /dev/null -w "%{http_code}\n" https://example.org'        # 200
docker exec hearth-build bash -c 'curl --noproxy "*" -m 5 https://example.org'                          # must fail
docker exec hearth-build bash -c 'curl -sS -m 10 -o /dev/null -w "%{http_code}\n" http://<lan-address>:8010'    # 403
docker exec hearth-build bash -c 'curl --noproxy "*" -m 5 http://<lan-address>:8010'                    # must fail
docker exec hearth-build bash -c 'curl -sS -m 10 -o /dev/null -w "%{http_code}\n" http://hearth-gateway:8000'   # 403
docker exec hearth-build bash -c 'curl -sS -m 10 http://glimmer:8000/v1/models'
docker exec hearth-build bash -c 'cd /tmp && pip download -q requests'
docker exec hearth-build bash -c 'opencode --version; ls /opt/std/skills; touch /etc/opencode/x'       # last must fail
```

Then in a chat: a family account must see neither the machine nor any `opencode/` model; in an admin chat in **Ask** mode, ask it to run `chmod 600 README.md` (an approval appears) and `git push` (refused).

## What is not verified

Verified without containers: the configs, scripts and helpers by the unit tests; the sandbox OpenCode config, hard denials, approval requests, skills, commands, keyless search and the wrapper against the real OpenCode 2.6.6 with a scripted model, with the config loaded from an isolated home rather than `/etc/opencode`; a generated project passing its own hooks.

Only a live run can show: the image build; Open Terminal and Squid starting with every capability dropped (and Squid writing its logs as `proxy`); the isolated network and the proxy refusals; the system config taking precedence from `/etc/opencode`; Open WebUI listing the machine's models, showing cards and approvals, and resuming a chat; the machine browser preview; a whole project built by Glimmer; the chat's latency while the agent works.

Known limits:

- `opencode acp` offers no `xhigh` choice in Open WebUI's effort control; if your account or a model default forces `reasoning_effort: xhigh` onto agent chats, the turn is refused. Leave it unset for them.
- A command started by the agent that detaches into its own process group can outlive an ordinary end of turn, until the container restarts.
- Addresses on the public internet that lead back into the house (a port forward on the router's public address) count as public.
- The network is IPv4 only.

## Sources

OpenCode 2.6.6 (the version on the host and in the image): [config](https://opencode.ai/v2/docs/config), [permissions](https://opencode.ai/v2/docs/permissions), [policies](https://opencode.ai/v2/docs/policies), [tools](https://opencode.ai/v2/docs/tools), [web search](https://opencode.ai/v2/docs/websearch), [network and proxy](https://opencode.ai/v2/docs/network), [ACP](https://opencode.ai/v2/docs/acp), [agents](https://opencode.ai/v2/docs/agents), [commands](https://opencode.ai/v2/docs/commands), [skills](https://opencode.ai/v2/docs/skills), [instructions](https://opencode.ai/v2/docs/instructions). The keys are `websearch.provider`, the permission actions `webfetch` and `websearch`, and the policy action `websearch.use`. There is no environment flag in 2.x (`OPENCODE_ENABLE_EXA` belongs to 1.x and does not occur in the 2.6.6 binary).

- [Open Terminal](https://github.com/open-webui/open-terminal) 0.19.4: `Dockerfile` (user `user`, uid 1000, passwordless sudo, a setgid file capability), `entrypoint.sh`, `open_terminal/agents/sessions.py` (one process per turn, `OPEN_TERMINAL_OPENCODE_COMMAND`), `agents/discovery.py` (the same command discovers models).
- Open WebUI v0.14.3: `utils/agents/{runner,acp,output}.py`, `utils/tool_permissions.py`, `utils/machines/tunnel.py`, `routers/{configs,chats}.py`.
- [Docker gateway modes](https://docs.docker.com/engine/network/port-publishing/#gateway-modes); Squid 6 `src/acl/DestinationIp.cc` and `src/ipcache.cc`.

Design and decisions: [lane G plan](design/hearth_lanes/G_build_agent_plan.md).
