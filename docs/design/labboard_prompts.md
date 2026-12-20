# Prompts for the LabBoard build (same text for every model; see local_agent_app_build_plan.md)

Run each prompt in a fresh OpenCode session in `/mnt/nvm/repos/labboard` (AGENTS.md from `labboard_AGENTS.md` in place, `opencode.jsonc` from the template).
Record per slice: model, wall time, prompt/completion tokens, tool-call errors, gates passed on the first run, and what a human had to fix.

## 0. Plan (no code)
You are building LabBoard, described in AGENTS.md. Do not write application code yet. Write `docs/PLAN.md` with: the database tables (columns, types, keys,
indexes) and why each index exists; the API endpoints (method, path, request and response models, paging); the frontend pages and the components on each;
the test list (one line per test: what it proves); the compose services and ports; and the order of the five build slices (database, API, containers,
frontend, intake and notes). Keep it under 250 lines. Then stop and wait.

## 1. Slice A: database
Read `docs/PLAN.md`. Create the backend project (`backend/pyproject.toml` with ruff and mypy config), the SQLAlchemy models, the Alembic setup and the first
migration for projects, tasks and notes, and the `db` service in `docker-compose.yml`. Prove it: start `db`, run `alembic upgrade head`, then `alembic downgrade base` and `upgrade head` again,
and write a pytest that checks the tables and indexes exist. Show the command outputs. Commit.

## 2. Slice B: API
Implement the repositories, services and routes for projects, tasks (including moving a task to another column and position) and notes, with cursor paging,
validation and consistent error responses. Write pytest tests against the real database, including a paging test over more than one page and a test that a
bad status is rejected. Run ruff, mypy and pytest and show the output. Commit.

## 3. Slice C: containers
Write the backend Dockerfile (multi-stage, non-root), add the `backend` service with a healthcheck and the settings it needs from environment variables, and make
`docker compose up -d --build db backend` work. Show `docker compose ps` healthy and a `curl` of `/health` and of the OpenAPI document. Commit.

## 4. Slice D: frontend
Create the SvelteKit app with generated API types (`npm run gen:api` from the backend's OpenAPI document), a boards list page, and a board page with the four columns.
Moving a task between columns works with buttons. Add the `frontend` service. Run `npm run check` and `npm run build`, start the stack, and describe what you see at the page
(open it with the browser tool if available; say plainly if you could not). Commit.

## 5. Slice E: intake form and notes
Add the public intake form page (name, title, description, priority, project) with client and server validation that creates an inbox task, and the notes pages
(list, create, edit markdown). Add backend and frontend tests for the form's validation. Run every gate once more, start the whole stack, and write a short `README.md` with the run commands
and what was verified and what was not. Commit.

## One-shot variant (plan, then do all the work)

Use this instead of prompts 0 to 5 to see how far a model gets on its own. Run it once per model on its own branch; stop it if it loops or burns more than 2 hours.

> You are building LabBoard, described in AGENTS.md, from an empty repository to a working stack. Work in this order and do not skip a step.
> 1. Write `docs/PLAN.md` (tables with columns and indexes and the reason for each index, API endpoints with paging, frontend pages, the test list, compose services,
>    and the five slices: database, API, containers, frontend, intake form and notes). Under 250 lines. Commit it.
> 2. Build one slice at a time in that order. After each slice run its gates (ruff check, ruff format --check, mypy, pytest -v against the real database,
>    npm run check, npm run build, docker compose ps showing healthy services, as far as they apply) and paste the real output into `docs/PROGRESS.md` with one line saying
>    what you verified and what you did not. Commit with a conventional message. Do not start the next slice while a gate is red.
> 3. If you are stuck on the same failure three times, write down what you tried in `docs/PROGRESS.md` and stop; do not weaken a test or skip a gate to continue.
> 4. At the end start the whole stack with `docker compose up -d --build`, check every service is healthy, and write `README.md` with the run commands, what was verified,
>    and what was not.
> Never claim something works unless you ran it in this session.

How to compare runs: slices finished, gates green on first run, number of human fixes, tool-call errors, tokens, wall time, and whether the stack comes up from a clean clone.
