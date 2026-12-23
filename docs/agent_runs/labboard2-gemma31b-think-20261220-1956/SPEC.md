# LabBoard v2: product spec (given to the agent as SPEC.md in its repo)

LabBoard is a project and task board for one home lab: a small, self-hosted Jira/Linear-style tool that runs in Docker on a server and is used from other
machines on the home network. One user, no login in v1 (leave one marked place to add auth). Think "my todo list for GPUs, NAS cleanups, model tests and repo work".
Build exactly what this document says; where it is silent choose the simplest option and write the choice in `docs/DECISIONS.md`.

## 1. Domain

- **Project**: `public_id` (UUID), `key` (2-5 uppercase letters, unique, e.g. `LAB`), `name` (1-80), `description` (markdown, optional), `color` (hex like `#3b82f6`, default `#3b82f6`), `archived` (bool), timestamps.
- **Task**: `public_id`, `project_id`, `number` (sequence per project, starts at 1), `ref` (`"LAB-12"`, computed), `title` (3-120), `description` (markdown, may be empty),
  `status` one of `inbox|todo|doing|done` (default `inbox`), `priority` 1 urgent, 2 high, 3 normal, 4 low (default 3), `due_date` (date or null), `labels` (list of 0-8 strings, 1-24 chars,
  lowercase, no spaces), `position` (integer order inside its status column), `source` (`manual|intake`), `requester` (string or null, only for intake), timestamps, `completed_at` (set when status becomes `done`, cleared otherwise).
- **Comment**: `public_id`, `task_id`, `body` (markdown, 1-4000), timestamps.
- **Note** (project level): `public_id`, `project_id`, `title` (1-120), `body` (markdown), timestamps.
- **Activity**: `public_id`, `project_id`, `task_id` (nullable), `kind` one of `task_created|status_changed|priority_changed|due_changed|comment_added|task_deleted`, `detail` (short text such as `todo -> doing`), `created_at`.
  Written by the service layer whenever the event happens; never edited.

## 2. Database rules (checked)

PostgreSQL 16, SQLAlchemy 2.0 async, Alembic. Integer primary keys inside, `public_id` UUID in the API. SQL only in `app/repositories/`. Cursor paging on `(created_at, id)` (or the sort key plus id), never OFFSET.
An index for every filter and sort used by the API (status, priority, due_date, project_id+status+position, label lookups, activity by project and time). One session per request, bounded pool, no query inside a loop.
Deleting a project deletes its tasks, comments, notes and activity. Migration must run on an empty database and downgrade cleanly.

## 3. API contract (paths, methods and field names must match exactly; JSON; errors use FastAPI's `{"detail": ...}`)

List endpoints return `{"items": [...], "next_cursor": "<opaque string>|null"}` and accept `limit` (1-100, default 25) and `cursor`.

| Method and path | Purpose | Success | Errors |
|---|---|---|---|
| `GET /health` | liveness and database check | 200 `{"status":"ok"}` | |
| `POST /api/projects` | create (`key`,`name`, optional `description`,`color`) | 201 project | 409 duplicate key, 422 validation |
| `GET /api/projects` | list (`archived=false` default) | 200 list | |
| `GET /api/projects/{key_or_id}` | one project by key or public_id | 200 | 404 |
| `PATCH /api/projects/{key_or_id}` | partial update incl. `archived` | 200 | 404, 422 |
| `DELETE /api/projects/{key_or_id}` | delete with everything in it | 204 | 404 |
| `GET /api/projects/{key_or_id}/summary` | `{"counts":{"inbox":n,"todo":n,"doing":n,"done":n},"overdue":n,"total":n}` | 200 | 404 |
| `POST /api/projects/{key_or_id}/tasks` | create task (`title` required; others optional) | 201 task | 404, 422 |
| `GET /api/projects/{key_or_id}/tasks` | filters `status`, `priority`, `label`, `q` (title/description, case-insensitive), `overdue=true`, `sort` = `position` (default), `due`, `priority`, `created`; with paging | 200 list | 404, 422 |
| `GET /api/tasks/{id_or_ref}` | one task by public_id or ref (`LAB-12`) | 200 | 404 |
| `PATCH /api/tasks/{id_or_ref}` | partial update (title, description, priority, due_date, labels) | 200 | 404, 422 |
| `POST /api/tasks/{id_or_ref}/move` | body `{"status": "...", "position": 0}`; renumbers the columns so positions stay dense | 200 task | 404, 422 |
| `DELETE /api/tasks/{id_or_ref}` | delete | 204 | 404 |
| `GET /api/tasks/{id_or_ref}/activity` | activity for one task, newest first, paged | 200 list | 404 |
| `POST /api/tasks/{id_or_ref}/comments` | `{"body": "..."}` | 201 comment | 404, 422 |
| `GET /api/tasks/{id_or_ref}/comments` | oldest first, paged | 200 list | 404 |
| `DELETE /api/comments/{id}` | | 204 | 404 |
| `POST /api/projects/{key_or_id}/notes` | `{"title","body"}` | 201 note | 404, 422 |
| `GET /api/projects/{key_or_id}/notes` | newest first, paged | 200 list | 404 |
| `PATCH /api/notes/{id}` and `DELETE /api/notes/{id}` | | 200 / 204 | 404, 422 |
| `GET /api/projects/{key_or_id}/activity` | project activity, newest first, paged | 200 list | 404 |
| `GET /api/search?q=` | tasks across all projects whose title/description match; each item has `ref` and `project_key`; paged | 200 list | 422 if `q` is empty |
| `GET /api/labels` | distinct labels with counts: `[{"label":"gpu","count":3}]` | 200 | |
| `GET /api/dashboard` | `{"projects":[{...project, "counts":{...}, "overdue":n}], "recent_activity":[last 10 across projects]}` | 200 | |
| `POST /api/intake` | public form: `requester` (1-80), optional `email` (valid format), `title` (3-120), optional `description`, optional `priority` (1-4, default 3), `project_key` | 201 task with `status` `inbox`, `source` `intake` | 404 unknown project_key, 422 validation |

Task JSON fields: `public_id, ref, project_key, number, title, description, status, priority, due_date, labels, position, source, requester, created_at, updated_at, completed_at`.
Invalid `status` or `priority` values, empty titles, more than 8 labels, and malformed dates are 422, never 500.

`python -m app.seed_homelab` loads a demo data set (3 projects, about 25 tasks over all four statuses and four priorities, labels such as `gpu`, `nas`, `models`, `docs`, some overdue, some comments and notes). Running it twice must not duplicate data.

## 4. Frontend (SvelteKit + TypeScript, static SPA build)

Pages and required `data-testid` attributes (checked by an automated script, so use them exactly):

- `/` **Dashboard**: header "LabBoard"; a card per project (`project-card`) showing key, name, a count per status and an overdue badge; "New project" button (`new-project`) opening a form; recent activity list (`activity-item`); search box (`search-input`) that lists matching tasks (`search-result`).
- `/projects/[key]` **Board**: project header with name, key and a summary bar; four columns (`column-inbox`, `column-todo`, `column-doing`, `column-done`) each with a count badge; task cards (`task-card`) showing ref, title, priority chip (`priority-chip`), label chips, due date (red when overdue); drag and drop between columns (HTML5) plus a "Move to" menu on each card (`move-menu`) for keyboard and touch; "New task" inline form per column (`new-task-input`); filter bar (`filter-q`, `filter-priority`, `filter-label`); a board/list toggle (`view-toggle`) where list view is a sortable table (`task-row`).
- `/tasks/[ref]` **Task detail**: editable title, markdown description (rendered, with an edit mode), status, priority, due date and label editors, comments (`comment-item`, `comment-input`), activity timeline (`activity-item`), delete with confirmation.
- `/projects/[key]/notes` **Notes**: list and edit markdown notes (`note-item`).
- `/intake` **Intake form**: fields requester, email, title, description, priority, project (`intake-form`, `intake-submit`), inline validation messages (`field-error`) and a success message with the new task ref (`intake-success`).
- Layout: top bar with logo, links to Dashboard and Intake, a theme toggle (`theme-toggle`) switching light and dark and remembering the choice (default follows `prefers-color-scheme`).

Design rules (the owner judged v1 "black and white and lacking appeal"; this is checked by a screenshot colour test as well as by eye):
- Design tokens as CSS variables in one `app.css`: spacing 4/8/12/16/24/32 px, radius 8 px, a system font stack, subtle shadows, a real colour palette for light and dark.
  Use: background `#f6f7f9` / `#0f1115`, surface `#ffffff` / `#171a21`, text `#1f2328` / `#e6e8ec`, accent `#3b82f6`; priority colours urgent `#e5484d`, high `#f5a524`, normal `#3b82f6`, low `#8b949e`; column header accents inbox grey, todo blue, doing amber, done green.
- Cards have borders, rounded corners and hover states; buttons have primary and secondary styles; visible focus rings; empty states with a short message; loading states and error toasts for failed requests; no unstyled browser-default controls on any page.
- Responsive down to 360 px wide (columns scroll horizontally on narrow screens). Accessible labels on every input.
- API types are generated from the backend OpenAPI document (`npm run gen:api`). All requests go to relative `/api/...` (the nginx container proxies them to the backend), so the app works from any machine on the LAN with no CORS setup.

## 5. Containers and the home network

- `docker-compose.yml` with `db`, `backend`, `frontend`; healthchecks on all three; `restart: unless-stopped`; multi-stage slim non-root images; named volume for the database; no `container_name`; project name from `COMPOSE_PROJECT_NAME`.
- Host ports: backend `127.0.0.1:18100`; frontend `${LABBOARD_BIND:-127.0.0.1}:18101` (set `LABBOARD_BIND` to the server's LAN address in `.env` to reach it from other machines; never publish the database or the backend on the LAN).
- The frontend image serves the built SPA with nginx: `index 200.html;`, `location / { try_files $uri $uri/ /200.html; }`, `location /api/` and `/health` proxied to `backend:8000`; the stock nginx page must be removed from the image.
- `.env.example` documents `LABBOARD_BIND`, the database user, password and name. `.env` is git-ignored. Migrations run on backend start.
- `README.md`: one-command start, how to reach it from another machine, how to seed demo data (`docker compose exec backend python -m app.seed_homelab`), how to run every test and linter, and a "What was verified / not verified" section that tells the truth.

## 6. Tests and gates

pytest (at least 30 backend tests against a real PostgreSQL: every endpoint's happy path and its 404/422/409 cases, paging over more than one page with no duplicates or gaps, each filter, move/renumbering, activity written, intake, cascade delete);
`ruff check`, `ruff format --check`, `mypy` clean; frontend `npm run check`, `npm run build` and a few Vitest tests for pure helpers (due-date and overdue logic, label parsing, markdown rendering).

## 7. How the agent verifies the UI (a 200 response is not proof)

`tools/screenshot.sh <url> <out.png>` (headless Chromium) and `tools/dump_dom.sh <url>` (the rendered HTML after the app runs) are in the repo. After building the frontend, start the stack, seed the demo data,
screenshot `/`, a board page, a task page and `/intake`, open each PNG with the read tool, and say what you see; use `dump_dom.sh` to confirm the `data-testid` elements exist. Record this in `docs/PROGRESS.md`. If you could not look, say so.
