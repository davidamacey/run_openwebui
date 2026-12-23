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

The prompt text is the file `docs/design/labboard_oneshot_prompt.txt` (`scripts/run_agent_build.sh` sends it as is).

How to compare runs: slices finished, gates green on first run, number of human fixes, tool-call errors, tokens, wall time, and whether the stack comes up from a clean clone.
