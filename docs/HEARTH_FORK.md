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
- Natively generated images and videos are linked to the chat that made them (`tools/builtin.py`).
- `hoverPlay.ts` and `neighbourId.ts` are copied from the owner's Cropwright gallery, with a provenance comment in each file.
- A **Gallery** item in the sidebar, shown to everyone who is signed in (`layout/Sidebar.svelte`).

### Models panel (Library > Models)

- Reads each connection's model status feed (`utils/images/model_feed.py`, `utils/images/connections.py`) and shows state,
  capabilities, memory, licence, "Try it" and, for admins, load and unload (`media/Models.svelte`,
  `routers/media.py`, route `library/models/`).
- Search box; models that cannot run now are hidden behind a "Show N unavailable" link; the tab shows the count.

### Loading status while generating

- A status line in the chat while an image or video model loads and generates (`utils/images/status.py`, used by
  `tools/builtin.py`; small change in `routers/videos.py`).

### Small changes to existing screens

- `chat/Tabs/Page.svelte`: the in-app tab shell has its own route table; Media and Models are added to it.
- `library/Library.svelte`, `LibraryRedirect.svelte`, `lib/types/index.ts`: the two new tabs and their counts.
- `artifacts/Artifacts.svelte`, `canvas/Canvases.svelte` (and the two new pages): a visible edge around the search boxes.
- `src/lib/i18n/locales/*/translation.json`: the new strings.

## Problems found while testing, fixed in the fork

| Symptom | Cause | Commit subject |
|---|---|---|
| Media and Models showed "Not found" | the tab shell's route table lacked them | fix(media): open Library > Media and Models inside the tab shell |
| Models panel returned HTTP 500 | the feed sends `null` for fields a model has not | fix(media): ignore null fields in the model status feed |
| Models panel returned HTTP 500 | a fractional `expected_load_s` failed an integer field | fix(media): accept fractional load times; one bad feed entry no longer breaks the model list |
| "Try it" on a chat model asked to read aloud | one fallback for every other kind | feat(media): search the Models panel, hide unavailable models by default, fix Try it for chat and file tools |

## Known gaps

- The fork has no tests of its own; it is checked by the live tests in `docs/test_results/hearth/`.
- The gallery shows only your own items, for admins too.
- Some new strings are English only in non-English locales.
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
