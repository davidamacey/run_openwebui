# Our Open WebUI fork: every change we carry

Base: Open WebUI **v0.14.3** (tag). Branch: `feat/media-gallery` in the local clone `/mnt/nvm/repos/open-webui`. The image
`hearth-webui:v0.14.3-hearth.1` is built from that branch by `scripts/hearth_webui_build.sh` (`scripts/hearth.sh build`).
The branch is **not pushed anywhere**: it exists only in that clone.

Everything else Hearth does (presets, tools, model services, settings) lives in this repository and needs no change to Open WebUI.

## What the fork adds

### Gallery (Library > Media)

- A list endpoint for the signed-in user's own generated images, videos and audio, with cursor paging, a type filter, a model
  filter and prompt search: `backend/open_webui/models/media.py`, `routers/media.py`, registered in `main.py`.
- The page: `src/lib/components/media/{Media,MediaItem,MediaDetailModal}.svelte`, `src/lib/apis/media/index.ts`, route
  `src/routes/(app)/library/media/`.
- The list is paged by a cursor on `(created_at, id)`, never `OFFSET`. Its index `ix_file_gallery` on upstream's `file`
  table is made at start (`CREATE INDEX IF NOT EXISTS`), not by an Alembic revision, so a rebase keeps one migration head.
- Audio lengths may be fractional, the model filter includes audio files of any name, and the detail view shows the licence
  and origin from `meta.data.media_output` when a file has them.
- Natively generated images and videos are linked to the chat that made them (`tools/builtin.py`).
- `hoverPlay.ts` and `neighbourId.ts` are copied from the owner's Cropwright gallery, with a provenance comment in each file.
- A **Gallery** item in the sidebar, shown to everyone who is signed in (`layout/Sidebar.svelte`).

### Models panel (Library > Models)

- Reads each connection's model status feed (`utils/images/model_feed.py`, `utils/images/connections.py`) and shows state,
  capabilities, memory, licence, "Try it" and, for admins, load and unload (`media/Models.svelte`,
  `routers/media.py`, route `library/models/`).
- Search box; models that cannot run now are hidden behind a "Show N unavailable" link; the tab shows the count.

### Connections and Tools (Library > Models, Library > Tools)

- `GET /api/v1/media/connections` (`routers/media.py`, helper `get_connections_feed` in `utils/images/model_feed.py`) reads the
  model controller's `GET <connection url>/hearth/connections` with the connection's own key and returns it as sent. When the
  controller cannot be reached or has no such route it answers `{"connections": [], "checked_at": null, "unavailable": true}`,
  never an error. For admins it adds `credentials`: for `hearth_photos` and `hearth_transcripts`, whether the admin sign-in
  valves are set (true or false; the values are never sent).
- A strip of connection chips (coloured dot, name; click for detail, latency and the tools that use it) at the top of the
  Models panel, refreshed when the panel opens and every 30 s (`media/ConnectionsStrip.svelte`, `media/connections.ts`).
- A **Tools** tab (`media/Tools.svelte`, route `library/tools/`): the tools the signed-in person may use (the standard tools
  list, so access control is Open WebUI's own), each with a status chip from the connections that list the tool in `used_by`
  (worst state wins; "No outside service" when none). Admins also see whether the two sign-in tools have credentials set.

### Gallery card details

- Each Library > Media card shows one muted line with the model (friendly name from the models feed, else the id) and how
  long it took; the detail view has the same as "Model" and "Took" (`media/mediaInfo.ts`).
- The time is stored as `meta.data.generation_seconds` by `run_with_status` (`utils/images/status.py`) on every file a
  generation makes, and served as `generation_seconds` in the media list. `seconds` stays the length of a clip. Items made
  before this change show no time.

### Audio in the chat

- A file of a reply with type `audio` (or an `audio/*` content type) is shown with the browser's own player
  (`chat/Messages/AudioFile.svelte`, `audioFile.ts`; `ResponseMessage.svelte`). The page's own element sends the sign-in
  cookie; a player inside a tool's sandboxed embed does not, and the file route answers it with 401.

### Loading status while generating

- A status line in the chat while an image or video model loads and generates (`utils/images/status.py`, used by
  `tools/builtin.py`; small change in `routers/videos.py`).
  It says whether the model is loading first, that a first picture can take several minutes, and the elapsed minutes and seconds.
  The status event carries `generation: true`, and `StatusHistory/GenerationBar.svelte` draws a moving bar under such a line (still when the person asks for reduced motion).

### Small changes to existing screens

- `chat/Tabs/Page.svelte`: the in-app tab shell has its own route table; Media and Models are added to it.
- `library/Library.svelte`, `LibraryRedirect.svelte`, `lib/types/index.ts`: the two new tabs and their counts.
- `library/Library.svelte`, `lib/types/index.ts`, `chat/Tabs/Page.svelte`: the Tools tab, its count and its route.
- `artifacts/Artifacts.svelte`, `canvas/Canvases.svelte` (and the two new pages): a visible edge around the search boxes.
- `src/lib/i18n/locales/*/translation.json`: the new strings.

### Build and development speed

- `Dockerfile`: the frontend and backend are built in separate stages; the frontend stage copies only what the build
  reads, so a backend-only change reuses it (432 s to 56 s on this server); npm, pip and uv downloads are kept in cache
  mounts; the standard library is compiled in its own layer. `FRONTEND_BUILD_HASH` is the commit id compiled into the
  frontend; `scripts/hearth_webui_build.sh` passes the last commit that touched the frontend inputs.
- `vite.config.ts`: `BUILD_SOURCEMAP=false` and `BUILD_COMPRESSED_SIZE=false` skip source maps and the gzip report
  (both on unless set; our build script sets both).
- `vite.config.ts`: the dev proxy passes the backend's own `Origin` for requests from the dev server's page, so sign-in
  works over plain HTTP on the LAN. Other sites' requests keep their `Origin` and are refused.
- A frontend change still takes about 6 to 7 minutes to build. For that, use `scripts/hearth.sh dev-ui`, which shows a
  saved change at once.

## Problems found while testing, fixed in the fork

| Symptom | Cause | Commit subject |
|---|---|---|
| Media and Models showed "Not found" | the tab shell's route table lacked them | fix(media): open Library > Media and Models inside the tab shell |
| Models panel returned HTTP 500 | the feed sends `null` for fields a model has not | fix(media): ignore null fields in the model status feed |
| Models panel returned HTTP 500 | a fractional `expected_load_s` failed an integer field | fix(media): accept fractional load times; one bad feed entry no longer breaks the model list |
| Sign-in on the dev server said "Invalid request origin" | without HTTPS the browser sends only `Origin`, which named the dev server | fix(dev): let a page from the dev server sign in to a backend with its own address |
| "Try it" on a chat model asked to read aloud | one fallback for every other kind | feat(media): search the Models panel, hide unavailable models by default, fix Try it for chat and file tools |

## Known gaps

- The fork has few tests of its own: `backend/open_webui/test/` and the `*.test.ts` files beside the gallery and the audio
  player. Audio playback in a browser is checked from this repository (`tests/hearth/wave/test_audio_playback.py`); the rest
  by the live tests in `docs/test_results/hearth/`.
- The gallery shows only your own items, for admins too.
- The fork's new strings are English only in non-English locales.
- `tools/builtin.py` keeps two lint warnings (I001, C901) that exist at the v0.14.3 tag.

## Moving to a new Open WebUI release

```bash
git -C /mnt/nvm/repos/open-webui fetch --tags
git -C /mnt/nvm/repos/open-webui switch feat/media-gallery
git -C /mnt/nvm/repos/open-webui rebase --onto <new-tag> v0.14.3 feat/media-gallery
scripts/hearth_fork_check.sh            # Node 22; frontend checks
scripts/hearth.sh build && scripts/hearth.sh up
```

The files most likely to conflict are the existing ones: `Sidebar.svelte`, `Page.svelte`, `Library.svelte`, `builtin.py`
and `main.py`. After a rebase, check `scripts/hearth_configure.py` against the new release's admin API (it is written for
v0.14.3) and run the live tests.

## Offering it upstream

Open WebUI's contribution rules ask for an issue or discussion first; code PRs target `dev` and need their CLA. Nothing has
been sent.
