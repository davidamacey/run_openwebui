# Pilot: build a small Svelte + FastAPI + Postgres app with the local coding agent

Status: PLAN, not started. Starts only after the Qwen/Gemma tests are done and `opencode` can drive a local model through one tool call.
Owner goal (2026-12-20): see what a semi-realistic from-scratch build looks like on local hardware only, with no cloud models.

## The app: "LabBoard", a project and task board with an intake form and notes

Small but not too small, reusable later as the starter for other Svelte/FastAPI apps, and useful on its own for tracking the model tests,
repo cleanups and todo items of the home lab.

- **Projects** (name, description, archived flag) hold **tasks** (title, description, status `inbox|todo|doing|done`, priority 1-4, due date, position
  inside its column). A **board** page shows one project's tasks in columns; tasks move between columns (buttons first, drag and drop as a stretch).
- **Intake form** (public page, no login): requester name, title, description, priority, project; server-side validation; creates a task in `inbox`.
- **Notes**: markdown notes attached to a project or a task; list and edit.
- **No auth in v1** (single user, home network); a clearly marked place to add it later.

## Stack and standards (from ~/.claude/CLAUDE.md, restated for the agent in the project's AGENTS.md)

- Backend: FastAPI + Pydantic v2, SQLAlchemy 2.0 async + Alembic, PostgreSQL. Integer primary keys inside, public UUIDs in the API; SQL only in a
  repository layer; handlers thin over services; cursor paging, never OFFSET; an index per query; bounded pool; request timeouts; OpenAPI generated from code.
- Frontend: SvelteKit + TypeScript, npm, `$lib` aliases, API types generated from the OpenAPI schema; pages: boards, board, intake, notes.
- Containers: `docker compose` with `db`, `backend`, `frontend`, healthchecks, multi-stage slim non-root images, data in a named volume.
- Quality gates: `ruff check`, `ruff format`, `mypy`, `pytest -v` (tests that fail when the code is wrong), `npm run check`, `npm run build`, pre-commit; conventional commits.

## How the pilot runs

1. New repo `/mnt/nvm/repos/labboard` (`git init`), `AGENTS.md` with the standards above, `opencode.jsonc` from `scripts/opencode_project_init.sh`.
2. The agent first writes `docs/PLAN.md` in that repo (schema, endpoints, pages, test list); I read it before any code is written.
3. Build in slices, each ending with its gates run: (a) DB + migrations + models, (b) API + tests, (c) compose + health, (d) frontend pages, (e) intake form + notes.
4. Measure per slice: model, tokens, wall time, tool-call errors, gates passed first time, human fixes needed. Run the same plan with a second model for comparison.
5. Open the page in a browser before calling the frontend done.

## Model order

Glimmer GPTQ INT4 + drafter via OpenCode first (fastest, Meta's coding claims); then Qwen3.8-27B FP8 via OpenCode (and Qwen Code if wanted);
Gemma 4 31B last. Same plan and prompts each time, separate branches.
