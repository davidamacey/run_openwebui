# Lane A: platform (Open WebUI build, central LAN setup, Docling, configure script, docs)

**Goal:** one Open WebUI for the household, built from our v0.14.3 branch, reachable on the LAN, Glimmer as the default chat model, documents
parsed by Docling on GPU 0, and image/video connections, tools and presets applied by one idempotent script.

**Premise:** Open WebUI keeps image and video connections in its database and only seeds a few env values on first boot
(`models/config.py seed_defaults`), so the declarative part is a script that talks to its admin API. Glimmer is used as is.

**Worktree:** `/mnt/nvm/repos/run_openwebui/.claude/worktrees/platform` on branch `hearth/platform` from `feat/hearth`. Never push, merge,
stash or touch another checkout. Use tools on PATH (`pre-commit`, `ruff`, `shellcheck`) and the shared `.venv` (see wave prerequisites).

**Depends on:** wave prerequisite W0 (the `docker-compose.yaml` diff is committed as 38f4c67 and the worktree is cut from it; `pytest.ini` and the `wave` tier exist).
Runs in parallel with B, C, D: they meet only through the file formats in `00_contract.md`.

**Read first (only these):** `docs/design/hearth_lanes/00_contract.md` (sections 2, 3, 5, 7, 9); `docker-compose.yaml`; `compose/glimmer-gptq.yaml`,
`compose/webui-endpoints.yaml`; `scripts/stack.sh`; `README.md`; `docs/README.md`; `.env.example`; Open WebUI clone (read only):
`backend/open_webui/config.py` lines 1380-1610 and 1720-1790 and 2000-2010, `env.py` 840-850, `routers/images.py` 245-300,
`routers/videos.py` 57-122, `routers/users.py` 465-500, `routers/tools.py` 579 and 718 and 1007, `routers/models.py` 412 and 1277,
`models/tools.py` `ToolForm`, `models/models.py` `ModelForm`, `routers/auths.py` (`signin`), `Dockerfile` ARGs.
Docs to cite: docling-serve `docs/configuration.md` and `docs/deployment.md` (gh api docling-project/docling-serve), Docker Compose variable
interpolation page (docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/), docs.openwebui.com/features/images and /video.

**Out of scope:** registry, llama-swap, gateway, `scripts/hearth.sh` (B); the Open WebUI source (C); tool and preset content (D).

**Model and effort:** Sonnet, medium.

**Standards:** `rules/docker.md` (pinned digests, healthchecks, no `.env` in images, `docker compose` with a space), `rules/shell.md`
(`set -e`, quoting, `[[ ]]`, bounded waits), `rules/python.md` (typed, `logging`, `pathlib`, 100 cols), secrets never printed, privacy hook
(no LAN IPs). Checks: `pre-commit run --files <touched>`, `docker compose ... config -q`, pytest unit tests below.

**Docs and libraries first:** the configure script uses only the stdlib (`urllib.request`, `json`) so it runs with `python3 -I` anywhere;
cite the Open WebUI router lines for every endpoint it calls. Docling image tag and env names from the docling-serve docs. Image build from a
git ref with `git archive <ref> | docker build -` (docs.docker.com/build/concepts/context/#tarball-contexts).

## Do

0. Move Gemma (decision D5): cut the service `vllm-gemma4-e4b` out of `docker-compose.yaml` into the new `compose/gemma4-e4b.yaml`, keeping
   the committed settings (`--max-model-len 60000`, `--max-num-seqs 4`, `--max-num-batched-tokens 20000`, `--limit-mm-per-prompt` 4 images) and
   its comments. Inline the YAML anchors it uses (`x-common-env`, `x-common-volumes`; the overlay must not rely on the base file's anchors),
   `restart: "no"`, GPU from an env var (`CUDA_VISIBLE_DEVICES: "${GEMMA4_E4B_GPU:-2}"`, default as today), `networks: oi_net`. Remove the two
   anchors from the base file if nothing else uses them. The base file then holds Open WebUI, Docling and Tika; Open WebUI points at Glimmer
   (`OPENAI_API_BASE_URL` in step 1 becomes the Glimmer URL). Add the overlay to the overlay list in `docs/HEARTH.md`.
1. `docker-compose.yaml`: add top-level `name: run_openwebui` (pins the network to `run_openwebui_oi_net`, which llama-swap's `docker run`
   joins). Service `open-webui`: `image: ${HEARTH_WEBUI_IMAGE:-hearth-webui:v0.14.3-hearth.1}`, `pull_policy: never`, `container_name: hearth-webui`,
   `restart: unless-stopped` (the Hearth set comes back by itself after a reboot, decision D3; `depends_on` Docling `service_healthy`), volume `${HEARTH_DATA:-/mnt/nas/apps/hearth}/webui:/app/backend/data`, ports
   `${HEARTH_BIND_ADDR:-127.0.0.1}:${HEARTH_PORT:-8010}:8080`, healthcheck on `http://localhost:8080/health`, logging 50m x 3, watchtower label,
   `TZ`. Remove the `IMAGE_GENERATION_ENGINE=comfyui`, `COMFYUI_BASE_URL`, `IMAGE_SIZE`, `IMAGE_STEPS` lines. Set `OPENAI_API_BASE_URL=http://vllm-glimmer-gptq:8000/v1`
   (the layers' `webui-endpoints.yaml` still overrides it).
2. Same file, `docling`: image `ghcr.io/docling-project/docling-serve-cu13:v1.43.0@sha256:<digest read with docker buildx imagetools inspect>`,
   `NVIDIA_VISIBLE_DEVICES=0` (the existing service uses `runtime: nvidia`; or `deploy.resources.reservations.devices.device_ids: ['0']`),
   `CUDA_DEVICE_ORDER=PCI_BUS_ID` (without it "0" may be another card), `CUDA_VISIBLE_DEVICES=0`, `DOCLING_DEVICE=cuda:0`, `UVICORN_WORKERS=1`, `DOCLING_SERVE_ENG_LOC_NUM_WORKERS=1`, `DOCLING_SERVE_MAX_SYNC_WAIT=300`,
   `DOCLING_SERVE_ENABLE_UI=false`, port `127.0.0.1:5001:5001`, `restart: unless-stopped`, healthcheck `/health`, logging, label.
   `tika`: `container_name: tika`, pin the current `-full` tag by digest (read the tag list on Docker Hub), `127.0.0.1:8009:9998`.
3. `compose/hearth.yaml` (new): override `open-webui` env with exactly the list in contract section 5 (plus `WEBUI_URL=${HEARTH_PUBLIC_URL:-http://localhost:8010}`,
   `WEBUI_SECRET_KEY`, `WEBUI_ADMIN_EMAIL`, `WEBUI_ADMIN_PASSWORD`, `WEBUI_ADMIN_NAME` from `.env`), `depends_on` docling (service_healthy);
   override `vllm-glimmer-gptq` with `restart: unless-stopped` only. Verify each Open WebUI variable name with `rg -n "^NAME =" backend/open_webui/config.py env.py`
   in the clone and list any that do not exist in the hand-back instead of keeping them.
4. `scripts/hearth_webui_build.sh <ref> <tag>` (defaults `HEARTH_WEBUI_REF`, `HEARTH_WEBUI_IMAGE`): `git -C /mnt/nvm/repos/open-webui archive --format=tar <ref> |
   docker build --build-arg BUILD_HASH=<short sha> --build-arg USE_CUDA=false -t <tag> -`; refuses a dirty ref; prints the image id. Not run in the lane.
5. `scripts/hearth_configure.py` (stdlib only, `python3 -I`): reads `HEARTH_PUBLIC_URL`, `WEBUI_ADMIN_EMAIL`, `WEBUI_ADMIN_PASSWORD`, `HEARTH_API_KEY`
   from the environment (never prints them, never logs request bodies with keys), signs in (`POST /api/v1/auths/signin`), then idempotently:
   a. `hearth/generated/webui-connections.json` -> `POST /api/v1/images/config/update` and `/api/v1/videos/config/update` (GET first, merge so
      connections not named `hearth-*` are kept, replace `${HEARTH_API_KEY}` placeholders);
   b. default permissions: GET `/api/v1/users/default/permissions`, set `features.image_generation` and `features.video_generation` true, POST;
   c. every `hearth/webui/tools/<id>.py` -> create or update (`/api/v1/tools/create`, `/api/v1/tools/id/{id}/update`) with public-read
      `access_grants` (without a grant a tool is invisible to non-admins, `utils/tools.py` 500-514), then
      `<id>.valves.json` -> `/api/v1/tools/id/{id}/valves/update` with placeholders filled;
   d. every `hearth/webui/models/<id>.json` -> `/api/v1/models/create` or `/api/v1/models/model/update`.
   Flags: `--dry-run` (prints the changes with secrets as `***`), `--only images|videos|permissions|tools|models`. Timeouts 30 s per call,
   non-zero exit with the server's `detail` on any failure. Missing input files are reported and skipped (B and D may not be merged yet).
6. `tests/hearth/unit/test_configure.py`: placeholder substitution, merge keeps foreign connections, dry-run masks secrets, payload shapes
   match `ImagesConfig`/`VideosConfig` field names (read from the clone). Watch each test fail first. Append the path to the `unit` tier in
   `scripts/guards/tiers.toml` (W0 filled its `runs` and created the `wave` tier).
7. `scripts/hearth_fork_check.sh <new-tag>`: in `/mnt/nvm/repos/open-webui/.claude/worktrees/rebase-check` (created and removed by the
   script), `git fetch --tags origin`, copy `feat/media-gallery` to a throwaway branch, `git rebase --onto <new-tag> v0.14.3`, report
   clean/conflicted files, abort and clean up. Read-only for `feat/media-gallery`.
8. `scripts/hearth_family_test.py` (Playwright, modelled on `scripts/app_tour.py`): signs in as a test user, phone viewport 390x844, uses `${HEARTH_PUBLIC_URL}` (never `127.0.0.1:8010`, which fails once `HEARTH_BIND_ADDR` is the LAN address), sends the
   two family prompts with no settings, waits up to 10 min for an `img` and 30 min for a `video` in the reply, opens `/library/media`, checks
   both tiles (aria-labels from `C_gallery.md`), saves screenshots and a `result.json` to `docs/test_results/hearth/<stamp>/`. Pending wave run.
9. Docs: `docs/HEARTH.md` (what Hearth is, first-time setup, `.env` names, profiles, accounts and approval, how a family member uses chat,
   documents, images, video and the gallery, where data lives, backup of `${HEARTH_DATA}`, OpenCode on the same Glimmer, "better RAG later"
   one line, troubleshooting, and "after a reboot everything starts by itself": Docker enabled at boot, `.env` present, the overlay list); README section and `docs/README.md` index entry; `.env.example` (every contract name, placeholders only);
   `CHANGELOG.md` Unreleased entries.

## Done when

- `docker compose -f docker-compose.yaml -f compose/glimmer-gptq.yaml -f compose/hearth.yaml config -q` exits 0 (with a throwaway env file of
  placeholders, never `.env`); same with `compose/hearth-studio.yaml` added once B is merged (wave).
- `pytest -v tests/hearth/unit/test_configure.py` green, each test seen red first; `python3 -I scripts/hearth_configure.py --help` works.
- `shellcheck` and `shfmt` clean; `pre-commit run --files <touched>` green (privacy scan included).

**Light checks only.** No compose up, no image build, no GPU, no `--all-files`.

## Commit plan (one per concern)

1. `build(compose): pin project name, Hearth Open WebUI build service, Docling cu13 on GPU 0, Tika pinned, localhost binds`
2. `feat(hearth): Open WebUI overlay with LAN, accounts, image, video and document settings`
3. `feat(hearth): Open WebUI image build from a git ref`
4. `feat(hearth): idempotent configure script with tests`
5. `chore(hearth): fork rebase check`
6. `test(hearth): Playwright family test (pending wave run)`
7. `docs(hearth): setup and family guide, env example, changelog`

**Pending wave run:** steps 4, 5 (live), 7 (on a newer tag when one exists), 8; Docling GPU memory; Open WebUI first boot with the env list.

**Hand-back (under 15 lines):** commits; red-then-green proof; hooks green on touched files; docs cited (URL or path); env names that did not
exist in v0.14.3; pending wave items; cleanup done; the nine corner-cut answers from `brief-template.md`.
