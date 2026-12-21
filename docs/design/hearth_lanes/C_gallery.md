# Lane C: Media gallery and generation status in Open WebUI (fork branch `feat/media-gallery`)

**Goal:** Library > Media in Open WebUI shows every image and video a user generated (grid, filters, prompt, model, size or length, date,
the chat it came from, "make it again"), and a running image/video generation shows "loading the model" or elapsed time instead of a silent wait.

**Premise:** the data already exists: `routers/images.py upload_image()` stores each generated image or video as a `file` row whose
`meta.data` holds `model`, `prompt`, `size` (images) or `video_id` (videos). Two gaps: the native tools (`tools/builtin.py generate_image`,
`generate_video`) pass no `chat_id`/`message_id` for saved chats, so no `chat_file` row links the file to its chat (the Legacy path in
`utils/middleware.py` around line 1744 does pass them); and there is no browsing page. This is a private fork (owner decision D1): the owner's own Cropwright gallery code is reused by copying and adapted to Open WebUI, and new
dependencies are allowed here. Keep the branch tidy anyway: no new setting, no schema migration, i18n via `$i18n.t` and `npm run i18n:parse`,
one logical unit per commit, screenshots. A PR upstream is optional later (the copied parts would then be re-checked against their dependency list).
A small diff keeps the rebase onto each new release cheap (`scripts/hearth_fork_check.sh`, Lane A).

**Worktree:** `/mnt/nvm/repos/open-webui/.claude/worktrees/gallery` on the existing branch `feat/media-gallery` (at tag v0.14.3). Never push,
fork, merge, stash or touch another checkout. `node_modules` (Node 22) is the one at the root of `/mnt/nvm/repos/open-webui`, linked into the worktree (decision D2, wave W0); install nothing.

**Depends on:** nothing. Parallel with A, B, D. The wave builds the Hearth image from this branch.

**Read first (only these):** `backend/open_webui/routers/images.py` (upload_image 544-583, openai path 645-707), `routers/videos.py`
(219-343, 433-444), `tools/builtin.py` 327-540, `utils/middleware.py` 1740-1750, `models/files.py` (`File`, `_file_columns`, `get_file_list`,
`search_files`), `models/chats.py` (`ChatFile`, `insert_chat_files` 3114-3178), `models/analytics_sessions.py` (`json_text`), `routers/artifacts.py`
(`search_artifacts` 77-110) and `models/artifacts.py` (`search_artifacts` 179-235) as the list pattern, `utils/images/connections.py`
(`get_openai_connection_models` 177-230), `main.py` router includes around 800-845, `src/lib/components/library/Library.svelte` and
`LibraryRedirect.svelte`, `src/routes/(app)/library/*`, `src/lib/types/index.ts` (`LibraryContext`), `src/lib/apis/artifacts/index.ts`,
`src/lib/components/notes/Notes.svelte` (URL query state, paging with `Loader`), `src/lib/components/common/Loader.svelte`, `Modal.svelte`,
`ImagePreview.svelte`, `src/lib/components/chat/Chat.svelte` 3680-3770 (`?q=`, `image-generation=true`, `video-generation=true`),
`.github/pull_request_template.md`, `docs.openwebui.com/features/images` and `/features/images/video`,
open-webui/docs `reference/plugins/events-and-ui.mdx` (status event shape `{description, done, hidden}`).
**Reuse by copying (D1, Q12 closed):** the Cropwright gallery in `/mnt/nvm/repos/OpenProcessor/.claude/worktrees/int-v080/frontend/src/lib/library/`
(for example `hoverPlay.svelte.ts`, `gridKeys.ts`, `mediaKind.ts`, `libraryUrl.ts`, the grid and tile files) and `src/lib/itemFilter/` (filter
state in the URL) is the owner's own code and is given away. Copy what fits, then rewrite only what must change for Open WebUI: its stores, API
client (`apis/*`), i18n keys, theme classes and the Svelte and Tailwind versions. Put a one-line provenance comment in each copied file
("from OpenProcessor Cropwright, author's own code"). Cropwright's `justified-layout` and virtual list `virtua` may be added as dependencies of
the private fork. Icons are not a concern. Read the nearby Open WebUI component first and keep its patterns where they differ.

**Out of scope:** run_openwebui repo files (A, B, D), thumbnails generation, sharing media between users, deleting media (the existing file
delete stays the way to remove one), any new DB table or index.

**Model and effort:** Sonnet, medium.

**Standards:** the PR template checklist; `rules/svelte.md` (backend sends exactly what is rendered, filters as query params, i18n, light and
dark themes); `rules/api.md` (thin handler, response model); `rules/database.md` as far as Open WebUI's layer allows: SQL only in
`models/`, reads by set (one query for the page, one for its chat links), columns selected without `data`, existing indexes
(`file.user_id`, `file.created_at`, `ix_chat_file_file_id`); paging is Open WebUI's `page` + `total` pattern (their code, owner decision "their
patterns"), noted in 99_open_questions Q9. Formatters: `ruff format` (single quotes, 120 cols, repo `pyproject.toml`), Prettier, ESLint.

## Do (backend)

1. `backend/open_webui/tools/builtin.py`: in `generate_image` and `generate_video`, build `metadata` as today for channels, and for saved
   chats (`is_saved_chat_id(__chat_id__)`) pass `{'chat_id': __chat_id__, 'message_id': __message_id__}` so `upload_image` links the file via
   `Chats.insert_chat_files` like the Legacy path. Nothing else changes in these functions except step 4's hook.
2. `backend/open_webui/routers/videos.py`: add `seconds` and `size` to the metadata dict given to `upload_image` in both the OpenAI and the
   ComfyUI branches (images already store `size` via `{**data, **metadata}`).
3. Media list, following `models/artifacts.py` + `routers/artifacts.py`:
   - `backend/open_webui/models/media.py` (new): Pydantic `MediaItem` (`id`, `kind` `image|video`, `url`, `content_type`, `prompt`, `model`,
     `size`, `seconds`, `created_at`, `chat_id`, `chat_title`, `message_id`), `MediaListResponse` (`items`, `total`), and `MediaTable` with
     `search_media(user_id, *, kind, model, query, skip, limit, db)` (files of the user whose `filename` starts with `generated-image` or
     `generated-video` and whose `meta.data.prompt` exists, `json_text` from `models/analytics_sessions.py` for `meta -> data -> model|prompt`,
     `query` words matched case-insensitively against the prompt, ordered `created_at desc, id desc`, total count like `get_file_list`), then one
     `ChatFile` join `Chat` query `WHERE file_id IN (...)` for chat id, title and message id; and `get_media_models(user_id, db)` (distinct models).
   - `backend/open_webui/routers/media.py` (new): `GET /search` (`query`, `kind`, `model`, `page` >= 1, page size 60 like artifacts),
     `GET /models`; `get_verified_user`; handlers only call `Media`.
   - `backend/open_webui/main.py`: import and `app.include_router(media.router, prefix='/api/v1/media', tags=['media'])` next to `files`.
4. Generation status: `backend/open_webui/utils/images/status.py` (new, used by both tools): `async def run_with_status(coro, *, emitter, noun,
   model_name, cold)` emits `{"type":"status","data":{"description":...,"done":False}}` at start ("Loading {model} on the GPU. The first
   {noun} takes longer." when `cold`, else "Creating {noun}...") and every 10 s with elapsed seconds, and a final `done: True`. Add
   `get_connection_model_status(request, connection, model) -> str | None` beside `get_openai_connection_models` in
   `utils/images/connections.py`: `GET {url}/models` with a 5 s timeout, normalises the entry's `status` (llama-swap and the gateway send an object
   `{"value": "loaded"|"unloaded"}`; a plain string is accepted too) and returns `loaded`, `unloaded` or `None` on any error or missing field. In `generate_image`/`generate_video`, wrap the existing `image_generations`/`image_edits`/
   `video_generations` call in `run_with_status` when `__event_emitter__` is set; `cold = status == 'unloaded'` (llama-swap says `loaded` for a model still starting, so the elapsed status covers that case). When
   the feed marks a video model `busy`, the status line says "busy making a video" (one-card: an image waits behind it). Strings through the backend's
   existing pattern for status text (check how other built-in tools word status lines with `rg -n "'type': 'status'" backend/open_webui`).

## Do (frontend)

- **Step 5.** `src/lib/apis/media/index.ts` (new): `searchMedia(token, {query, kind, model, page})` and `getMediaModels(token)`, styled like
   `apis/artifacts/index.ts`, types `MediaItem`, `MediaListResponse` mirroring the backend model.
- **Step 6.** `src/lib/components/media/Media.svelte` (new): filter row (search box, kind pills All/Images/Videos, model select fed by `getMediaModels`),
   state kept in the URL query (`query`, `kind`, `model`) the way `Notes.svelte` reads `$pageUrl.searchParams`; a responsive square grid
   (`grid-cols-2` phone up to `grid-cols-6`), `loading="lazy"` images, `Loader` for the next page, empty state with a link to a new chat.
   `MediaItem.svelte` (new): one tile, a `button` with `aria-label="{kind}: {first 80 characters of prompt}"`, image `object-cover`, video
   `<video preload="metadata" muted playsinline>` that plays on hover after 300 ms, never on touch, never with `prefers-reduced-motion`.
   `MediaDetailModal.svelte` (new, on `Modal`): the full image or a video with controls, prompt (copy button; `navigator.clipboard` is missing on plain-HTTP LAN pages, so fall back to selecting the text with `document.execCommand('copy')`), model, size or length, date, link
   "Open chat" (`/c/{chat_id}`, hidden when no chat), "Make again" (`/?q={encodeURIComponent(prompt)}&image-generation=true` or `&video-generation=true`),
   download link, left/right keys step through the loaded list.
- **Step 7.** `src/routes/(app)/library/media/+page.svelte` (new) renders `Media`. `Library.svelte`: section `media` with its count, shown when
   `$config?.features?.enable_image_generation || $config?.features?.enable_video_generation`; include it in `allowed` and in
   `loadLibraryCounts`. `LibraryRedirect.svelte`: `/library` falls back to media when the other sections are hidden. `src/lib/types/index.ts`:
   `media` in `LibraryContext.libraryCounts`.
- **Step 8.** `npm run i18n:parse` for the new strings; commit the locale changes in the same commit as the strings.

## Done when

`ruff format --check` and `ruff check` on the touched Python files; `npx prettier --check` and `npx eslint` on the touched frontend files;
`npm run check` reports no new errors in touched files (compare with the count on the tag); a backend import smoke test
`python -c "import open_webui.routers.media"` is not possible without the backend deps, so it is a wave item. PR-description draft (title
`feat: media gallery in the Library and generation status for image and video tools`, summary, verification steps, screenshot list) written to
`.claude/work/pr_media_gallery.md` in the worktree (git-ignored via `.git/info/exclude`).

**Light checks only:** no `npm run build` (the Docker build in the wave does it), no backend run, no GPU.

## Commit plan (each a reviewable unit, conventional titles as Open WebUI uses them)

1. `fix: link natively generated images and videos to their chat` (steps 1, 2)
2. `feat: list generated media` (step 3)
3. `feat: show model loading and progress while generating images and videos` (step 4)
4. `feat: Media section in the Library` (steps 5-7)
5. `i18n: strings for the Media section and generation status` (step 8)

**Pending wave run (screenshots with Playwright, phone and desktop, light and dark):** Library > Media grid with images and a video, each filter,
detail modal with "Open chat" landing on the right message, "Make again" prefilling chat, status line "Loading ... on the GPU" on a cold model
and the elapsed status on a warm one, a chat from before the change (no `chat_file` link) shows "Open chat" hidden, a second user sees none of
the first user's media, `/api/v1/media/search` query plan on SQLite (`EXPLAIN QUERY PLAN` uses `file` user_id index).

**Hand-back (under 15 lines):** commits; checks run with results; Cropwright files copied (list, each with its provenance comment) and what was rewritten; anything that
did not fit Open WebUI's patterns; pending wave items; cleanup; the nine corner-cut answers from `brief-template.md`.

Node: Open WebUI v0.14.3 requires Node >=18.13 <=22; use `PATH=$HOME/.nvm/versions/node/v22.22.0/bin:$PATH` for every npm/npx command in the clone (the default Node 26 fails with EBADENGINE). `node_modules` is installed once at the root of the clone and shared by every agent (D2).
