# Lane B: serving (registry, llama-swap, video gateway, status feed, `scripts/hearth.sh`)

**Goal:** image and video models start when first asked for, stop after a quiet period, share GPU 0 safely with Glimmer and Docling, and
report their state; all from one registry file, driven by `scripts/hearth.sh up|down|status|models`.

**Premise:** llama-swap (v285) already does on-demand start, TTL unload and GPU-pool planning for the OpenAI image routes; we only generate
its config. It does not route `/v1/videos` and cannot see an async video job as "in flight", hence the small gateway (contract section 1).

**Worktree:** `/mnt/nvm/repos/run_openwebui/.claude/worktrees/serving` on branch `hearth/serving` from `feat/hearth`. Never push, merge,
stash or touch another checkout. Shared `.venv` at `/mnt/nvm/repos/run_openwebui/.venv` (wave prerequisite W0.2); install nothing.

**Depends on:** nothing but the contract. Parallel with A, C, D. D consumes the gateway's `/v1/hearth/*` endpoints exactly as written in
contract section 6; A's configure script consumes `hearth/generated/webui-connections.json` in the shape below.

**Read first (only these):** `00_contract.md` (all); `compose/glimmer-gptq.yaml`, `compose/glimmer-gptq-draft.yaml`, `scripts/stack.sh`,
`.gitignore`, `scripts/guards/tiers.toml`; `models/image-video-gated.manifest`, `image-video-open.manifest`, `image-flux2-noncommercial.manifest`.
llama-swap (cite each): README, `docs/config.example.yaml` (models, ttl, cmdStop, capacities, evict_cost, routing.capacity, apiKeys, macros
`${env.X}`, healthCheckTimeout, unloadTimeout), kb `guides/model-runtime/ttl-and-unloading.md`, `guides/routing/groups-and-matrix.md`
(capacity section), `guides/connectivity/upstream-passthrough.md`, `guides/operations/container-security.md`, `internal/server/api.go`
(`handleRunning`, `handleListModels`) via `gh api repos/mostlygeek/llama-swap/contents/<path>`. vLLM-Omni at tag v0.35.0rc1 (same way):
`recipes/LTX/LTX-2.5.md`, `recipes/models/black-forest-labs/flux-3-image-klein.yaml`, `recipes/black-forest-labs/FLUX.2-klein.md`,
`recipes/Qwen/Qwen-Image-2512.md`, `docs/serving/videos_api.md`, `docs/serving/image_generation_api.md`, `docs/user_guide/diffusion/cpu_offload.md`,
`docs/user_guide/diffusion/offloader/module_offload.md` and `layerwise_offload.md`, `docs/configuration/gpu_memory_utilization.md`.
FastAPI (fastapi.tiangolo.com: Request Files / Form, Dependencies, Testing), httpx (Timeouts, Multipart), respx (mocking httpx).

**Out of scope:** Open WebUI compose/env and configure script (A); fork (C); tool and presets (D). Never edit `docker-compose.yaml`.

**Model and effort:** Sonnet, medium.

**Standards:** `rules/api.md` (thin handlers over a service module, timeouts on every outgoing call, bounded queue answering 429 with
`Retry-After`, response models), `rules/python.md`, `rules/docker.md` (multi-stage, slim, digest-pinned `FROM`, non-root, healthcheck,
`ADD --checksum`), `rules/shell.md`. Red-then-green unit tests. No dead code: no endpoint Open WebUI or the tool does not call.

**Docs and libraries first:** registry validation with `jsonschema` (Draft 2020-12), YAML with PyYAML `safe_load`, HTTP with `httpx`
(async client, explicit `httpx.Timeout`), multipart in FastAPI with `UploadFile`/`Form`, tests with FastAPI `TestClient` and `respx`.
The in-process job table is justified in `docs/HEARTH_SERVING.md`: the job is one upstream wait, not CPU work; results are copied by Open
WebUI right away; a restart loses in-flight jobs and Open WebUI reports them failed. Celery would add Redis for no gain.

## Do

1. **Read the image, no GPU.** The ~21 GB image is pulled in W0 (it is already on this host): run `docker image inspect vllm/vllm-omni:v0.35.0rc1` and
   stop with a hand-back note if it is absent; never `docker pull` in a lane. Then `docker run --rm --entrypoint python3 vllm/vllm-omni:v0.35.0rc1 -c '<print paths>'` and `rg` in a
   `docker create` + `docker cp` copy under `.claude/tmp/serving/` to confirm: the serve entrypoint, `--diffusion-offload-config`,
   `--vae-use-tiling`, `--stage-overrides`, `/health`, and how the LTX-2.5 pipeline finds `latent_upsampler`, the ConvVAE and any Hub files
   when `HF_HUB_OFFLINE=1`. Write the findings (with file paths inside the image) into `docs/HEARTH_SERVING.md`. Delete the copy after.
2. `hearth/registry.schema.json` and `hearth/registry.yaml` exactly as contract section 4, with entries `muse-glimmer-gptq`, `docling`,
   `flux-3-image-klein`, `flux-2-klein-4b`, `flux-2-klein-9b`, `flux-2-dev`, `qwen-image-2512`, `ltx-2.5-distilled`. Revisions from the
   manifests. Placement numbers are the contract's starting values; each carries `measured: false` (a contract section 4 key; `--check` rejects unknown keys) until the wave fills it. `extra_mounts` and `env` as in section 4.
3. `hearth/gateway/hearth_gateway/registry.py` (load, validate, availability rules of contract section 4 incl. the `<rev>.sha256` check) and
   `render.py` writing to `hearth/generated/` (git-ignored; add to `.gitignore`):
   - `llama-swap.yaml`: `apiKeys: ["${env.HEARTH_API_KEY}"]`, `healthCheckTimeout: 900`, `globalTTL: 0`, `routing.router.use: capacity` with the
     profile's pools, one model per available `route: swap|gateway` entry: `name`, `cmd` (contract section 8, offload args from placement),
     `cmdStop`, `proxy`, `checkEndpoint: /health`, `ttl`, `unloadTimeout: 45`, `capacities: {<pool>: vram_mb}`, `evict_cost`, `metadata: {kind, gpu}`, the `cmd` template of contract section 8 (HEARTH_CACHE_ROOT, `--pull never`, `-e HF_HUB_OFFLINE=1`, explicit
     `--gpu-memory-utilization`, LTX model class, ConvVAE override and the sidecar mount from `extra_mounts`).
     Video models are listed too (the gateway reaches them through `/upstream/<id>/...`).
   - `availability.json`: id, available, reason per model (contract section 4), written beside the other generated files.
   - `webui-connections.json`: `{"images": <ImagesConfig body>, "videos": <VideosConfig body>}` with connection ids `hearth-images`
     (url `http://hearth-swap:8080/v1`) and `hearth-video` (url `http://hearth-gateway:8000/v1`), key `"${HEARTH_API_KEY}"`, `model_ids` = available
     image models, and every video entry for `hearth-video` (an unavailable one fails friendly in the gateway, never "model not found"), `size` and `seconds` from registry defaults, `access_grants: [{"principal_type":"user","principal_id":"*","permission":"read"}]`,
     image `capabilities: {"image_generation": true, "image_edit": false}`, defaults `hearth-images:<defaults.image>`, `hearth-video:<defaults.video>`.
     Field names must match `ImagesConfig`/`VideosConfig` in the clone's `routers/images.py` and `routers/videos.py`.
   - `profile.env`: `GLIMMER_GPTQ_GPU_UTIL`, `GLIMMER_GPTQ_MAX_LEN`, `GLIMMER_GPTQ_MAX_SEQS`, `HEARTH_GLIMMER_LAYERS` (`+`-joined).
   - `docs/hearth_models.md` (committed): one table, all profiles, with availability and measured columns.
   `scripts/hearth_render.py` is a thin CLI (`--profile`, `--check`, `--docs`, `--list`) adding `hearth/gateway` to `sys.path`.
4. Gateway app (`hearth/gateway/hearth_gateway/`: `app.py` routes only, `jobs.py` service, `status.py` service, `upstream.py` httpx client,
   `settings.py`): bearer `HEARTH_API_KEY` on everything except `GET /health`.
   - `GET /v1/models` -> `{"object":"list","data":[{"id","object":"model","name","status":{"value":"loaded"|"unloaded"}}]}` for video models
     (the object shape llama-swap sends, contract section 6).
   - `POST /v1/videos` (multipart `model`, `prompt`, `seconds`, `size`, optional `input_reference` file, extra fields ignored) -> job
     `{"id","object":"video","model","status":"queued","progress":0,"created_at","seconds","size"}`. One worker per model (concurrency 1),
     queue bound 4 -> 429 `Retry-After: 60`. Worker: first test whether `/v1/videos/sync` takes `seconds` and `size` natively (`videos_api.md` lines 62-63) and convert only if not; else `seconds -> num_frames = round(s*fps/8)*8+1` (clamped to `max_seconds`), `size ->
     width,height` rounded down to `size_multiple`, then `POST http://hearth-swap:8080/upstream/<id>/v1/videos/sync` (timeout read 1800 s,
     connect 10 s) with `num_frames`, `width`, `height`, `fps`, the prompt and the reference image. Status `in_progress` once llama-swap
     reports the model `ready`; result written to `/data/videos/<job>.mp4`; `completed` or `failed` with `{"error":{"message"}}`; an unavailable model fails at once with the registry `reason` (e.g. "video needs the second GPU"). `busy: true` in the feed while a job runs.
   - `GET /v1/videos/{id}` (record), `GET /v1/videos/{id}/content` (`video/mp4`). Jobs table bounded to 64 records; files deleted after 3600 s
     or above 20 files; the directory is emptied at start.
   - `GET /v1/hearth/status`, `POST /v1/hearth/models/{id}/load` (202), `POST /v1/hearth/models/{id}/unload` (409 when a job runs on it),
     exactly as contract section 6; llama-swap `/running` and static `/health` probes with 2 s timeouts, 2 s cache.
5. Images: `hearth/swap/Dockerfile` (`FROM docker:<cli tag>@sha256:...`, `ADD --checksum=sha256:<from llama-swap_285_checksums.txt>`
   the `linux_amd64` tarball of release v285, non-root user, `CMD ["llama-swap","-config","/etc/hearth/llama-swap.yaml","-listen","0.0.0.0:8080","-watch-config"]`);
   `hearth/gateway/Dockerfile` (multi-stage, `python:3.12-slim@sha256:...`, non-root, healthcheck), `hearth/gateway/pyproject.toml` with pinned deps.
6. `compose/hearth-studio.yaml`: `hearth-swap` (docker.sock, `group_add: ["${DOCKER_GID}"]`, the `hearth/generated/` **directory** read-only (not the single file: an atomic rewrite leaves the container on the old inode), `HEARTH_API_KEY`,
   `/mnt/nas/ai/models` not needed inside it) and `hearth-gateway` (registry and `hearth/generated/availability.json` read-only, `${HEARTH_DATA}/gateway:/data`, `HEARTH_PROFILE`,
   `HEARTH_API_KEY`), both per contract section 2.
7. `scripts/hearth.sh`: `render`, `build` (gateway, swap, then `scripts/hearth_webui_build.sh`), `up` (render, refuse if a non-Hearth process
   holds GPU 0 unless `--force`, remove stale `label=hearth.model` containers, `docker compose --env-file .env --env-file hearth/generated/profile.env`
   with base + Glimmer layers from the profile + `compose/hearth.yaml` + `compose/hearth-studio.yaml`, named services only), `down`
   (unload all, stop the named services, remove `hearth-m-*`), `status` (status feed + `nvidia-smi` per GPU), `models` (`render --list`),
   `configure` (a safe `.env` parser or `docker compose --env-file`, never `set -a; . ./.env`, which breaks on `$` and spaces; then `python3 -I scripts/hearth_configure.py "$@"`), `logs <service>`. `up` also creates `${HEARTH_DATA}/gateway` and the cache directories with the owner of the non-root gateway (Docker would create them root-owned), and waits for the healthchecks so the stack is ready without a person.
8. Tests in `tests/hearth/unit/`: schema rejects unknown keys; availability (missing sha256, pool too small, no placement); llama-swap YAML
   for each profile (snapshot of the dict, not the text); `webui-connections.json` fields; frame/size rounding; queue full -> 429; worker
   success and upstream error paths with respx; auth required; status mapping of every llama-swap state (`stopped`, `starting`, `ready`, `stopping`, `shutdown`); committed `docs/hearth_models.md`
   equals the render output. Append the path to the `unit` tier (W0 created `pytest.ini`, the `wave` marker and both tiers). Wave-only tests in `tests/hearth/wave/` marked `wave` (live swap + gateway).
9. `docs/HEARTH_SERVING.md`: how swapping works, the cmd template, the memory table with sources and "to measure" cells, the docker.sock
   trade-off, how to add a model (one registry entry), how to switch profile, troubleshooting (stale container name, cold-load timeouts), and one-card queueing: an image asked during a long video waits (llama-swap queues rather than stop a busy model).

## Done when

`.venv/bin/pytest -v tests/hearth/unit -k "not configure"` green with each test seen red first; `python3 scripts/hearth_render.py --check`
and `--profile two-card --check` pass; `shellcheck`/`shfmt` clean; `docker compose -f docker-compose.yaml -f compose/hearth-studio.yaml config -q` with placeholder env (`oi_net` is defined in the base file);
`pre-commit run --files <touched>` green.

**Light checks only:** no compose up, no image build, no GPU, no `--all-files`. Step 1's CPU-only `docker run --rm --entrypoint python3` and
`docker create`/`docker cp` are allowed for reading the image.

## Commit plan

1. `feat(hearth): model registry and schema`
2. `feat(hearth): render llama-swap config, Open WebUI connections and model table`
3. `feat(hearth): video gateway with job queue and status feed`
4. `build(hearth): llama-swap and gateway images, studio compose layer`
5. `feat(hearth): hearth.sh up, down, status, models`
6. `docs(hearth): serving guide and findings from the vLLM-Omni image`

**Pending wave run:** every model's load and peak (fills `vram_mb`, `expected_load_s`, `measured: true`), live swap and gateway tests, `hearth.sh up/down`.

**Hand-back (under 15 lines):** commits; red-then-green proof; hooks green; docs cited; image findings (step 1) in one line each; pending
wave items; cleanup; the nine corner-cut answers from `brief-template.md`.
