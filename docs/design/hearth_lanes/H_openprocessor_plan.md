# Lane H: photos from OpenProcessor in Hearth (pointer)

Status: plan only, 2026-12-21. Nothing built. The full plan (what OpenProcessor offers, phases, contracts, GPU
sharing, risks, open decisions) lives in the owner's private suite planning repo as
`docs/plans/hearth-openprocessor.md`; this file lists only what would change here.

Goal: from the family chat, search the family's own photo library, ask about a photo, and open it in Cropwright,
with each person seeing only their own library.

## What would change in this repo

| Phase | Change |
|---|---|
| 1 | `hearth/webui/tools/hearth_photos.py` + `hearth_photos.valves.json`: read-only tool with `find_photos`, `describe_photo`, `list_people`; `Valves` (`photos_url`, `cropwright_url`, `timeout_s`, `max_results`, `thumb_px`) and `UserValves` (`openprocessor_key`, `library`): each person pastes their own OpenProcessor key (`library.read`, one library, an expiry) |
| 1 | `scripts/hearth_configure.py`: install the tool, grant it to Family only (Kids get nothing); a line in the `hearth` preset prompt (`hearth/webui/models/hearth.json`) |
| 1 | Network overlay so `hearth-webui` reaches OpenProcessor's API by an alias on a shared Docker network (never OpenProcessor's internal network); addresses only in `.env`, placeholders in `.env.example` |
| 1 | `tests/hearth/unit/test_photos_tool.py` against a fake API built from OpenProcessor's generated contract: no key, 401/403/404/503, result cap, HTML escaping in the thumbnail embed |
| 1 | Docs: a section in `docs/hearth_chat_tools.md`; "Your photos" in `docs/HEARTH.md` (making and pasting the key, what is stored in chats) |
| 2 | More tool methods: collections (events, trips, albums, memories), similar photos, "what is this"; optional writes (save a generated image to the library, make a memory) behind a confirmation; read-only project-workspace methods for adults with a `curation.read` key |
| 3 | Fork (`open-webui`, `feat/media-gallery`): a **Photos** sidebar link to Cropwright; optionally a Library > Photos tab. The search bar waits for the suite's cross-app search; record any fork change in `docs/HEARTH_FORK.md` |

Live wave (not lane checks): two Family accounts with different libraries see only their own; a Kids account has no
photo tool; hidden, trashed and locked photos never appear; a thumbnail opens the right photo in Cropwright.
