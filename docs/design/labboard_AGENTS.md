# AGENTS.md for LabBoard (copied into the new repo at the start of the build)

LabBoard is a small project and task board: projects hold tasks in columns (inbox, todo, doing, done), a public intake form creates inbox tasks,
and markdown notes attach to projects or tasks. Single user, home network, no auth in v1 (leave one clearly marked place to add it).

## Stack
- Backend `backend/`: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 async (asyncpg), Alembic, PostgreSQL 16. Package `app/`.
- Frontend `frontend/`: SvelteKit, TypeScript, npm only. API types are generated from the backend's OpenAPI schema (`npm run gen:api`).
- `docker-compose.yml`: services `db`, `backend`, `frontend`, each with a healthcheck. Multi-stage images, slim base, non-root user. Data in a named volume.
  Other projects share this machine: publish only `backend` on `127.0.0.1:18100` and `frontend` on `127.0.0.1:18101` (the database has no host port), set no
  `container_name`, and take the project name from `COMPOSE_PROJECT_NAME`. Only touch containers of this compose project (use `docker compose`, never `docker rm/stop/kill/system`).

## Rules (they are checked, not suggestions)
- Database: integer primary keys inside, a public UUID column for anything the API exposes; SQL only in `app/repositories/`; no query inside a loop;
  cursor paging on `(created_at, id)`, never OFFSET; an index for every query's filter and order; bounded connection pool; one session per request.
- API: handlers are thin and call services in `app/services/`; no blocking calls in handlers; request timeouts; list endpoints take `limit` (max 100) and `cursor`.
- Python: type hints on every signature, `ruff check`, `ruff format`, `mypy` clean; `logging`, never `print`; no dead code; no copy of something that already exists.
- Frontend: `npm run check` and `npm run build` pass; `$lib` imports; no `any`.
- Tests: pytest, in `backend/tests/`; every test must fail if the code is wrong (watch it fail before the fix). Database tests use a real PostgreSQL from compose, not mocks.
- Git: conventional commits (`feat(api): ...`), small commits, never `--no-verify`.

## How to work
- Work in the slice you are given; do not start the next one. At the end of each slice run its gates and show the real output.
- If a command fails, read the error and fix the cause; never weaken or delete a test to make it pass.
- Say what you did not verify. Do not claim something works unless you ran it.
