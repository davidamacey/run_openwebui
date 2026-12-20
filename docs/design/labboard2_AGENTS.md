# AGENTS.md: LabBoard v2

You are building LabBoard, a project and task board for one home lab (Svelte + FastAPI + PostgreSQL in Docker, used from other machines on the home network).
**`SPEC.md` is the product spec: read it first and build what it says.** `docs/standards/` holds the engineering standards for this repo (python, api, database, svelte, docker, shell, security): read the ones that
apply before you write that kind of code, and follow them. Skills for Docker, env files, tests and audits are available through the skill tool: load `docker-dev` before you write compose or Dockerfiles,
and use `test-integrity-guards`, `env-audit` and `codebase-audit` when you check your own work.

## Working rules
- Plan before code: write `docs/PLAN.md` (tables and indexes with reasons, endpoints, pages and components, test list, build order) and commit it. Then build in the slices of the prompt you are given, one at a time.
- After each slice run its gates and paste the real output into `docs/PROGRESS.md` with one line saying what you verified and what you did not. Do not start the next slice while a gate is red.
- If a command fails, read the error and fix the cause. Never weaken or delete a test to make it pass. If you are stuck on the same failure three times, write down what you tried in `docs/PROGRESS.md` and stop.
- A 200 response is not proof that a page works. Use `tools/screenshot.sh` and `tools/dump_dom.sh` (see SPEC.md section 7), look at the images with the read tool, and say what you see.
- Choose the simplest option where the spec is silent and record it in `docs/DECISIONS.md`. Do not add features the spec does not list.
- Never claim something works unless you ran it in this session. Say plainly what you did not verify.

## Machine rules (other projects share this server)
- Host ports are fixed by SPEC.md (backend `127.0.0.1:18100`, frontend `${LABBOARD_BIND:-127.0.0.1}:18101`). The database has no host port. Never publish anything else on the host.
- No `container_name`; the compose project name comes from `COMPOSE_PROJECT_NAME`. Touch only this project's containers: use `docker compose ...`, never `docker rm/stop/kill/system/run`.
- Stay inside this repository. Do not read or write `.env` files outside it. Never `git push`.

## Code and git
- Backend `backend/` (Python 3.12, package `app/`), frontend `frontend/` (SvelteKit, TypeScript, npm only), compose at the root, tools in `tools/`.
- Conventional commits (`feat(api): ...`), small commits, one per slice at least. Never `--no-verify`.
- Type hints everywhere; `ruff check`, `ruff format`, `mypy` clean; `npm run check` and `npm run build` pass; tests fail when the code is wrong.
