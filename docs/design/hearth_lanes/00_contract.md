# Hearth: interface contract shared by lanes A-D

Status: plan, 2026-12-20. Every lane card (`A_platform.md`, `B_serving.md`, `C_gallery.md`, `D_tools.md`) builds against this file. A lane that
needs a name, port, path or format not written here stops and asks the coordinator; it does not invent one. Sources read are listed at the end.

## 1. What runs where

```
phone / laptop on the LAN
   |  http://<server-ip>:8010   (the only LAN-facing port)
open-webui  (container hearth-webui, image built from our Open WebUI v0.14.3 branch feat/media-gallery)
   |-- chat, vision, coding help --> vllm-glimmer-gptq:8000/v1   (always on, GPU 0, plain vLLM, no proxy in between)
   |-- document parsing ----------> docling:5001                  (GPU 0, Tika kept as a fallback engine)
   |-- images (OpenAI images API) -> hearth-swap:8080/v1          (llama-swap; starts/stops one vLLM-Omni container per image model)
   |-- video (OpenAI videos API) --> hearth-gateway:8000/v1       (our thin adapter) --> hearth-swap /upstream/<model>/v1/videos/sync
   `-- switchboard tool ----------> hearth-gateway:8000/v1/hearth/...  (status feed, load, unload)
OpenCode on the host ------------> 127.0.0.1:8018/v1 (the same Glimmer server)
```

Routing decisions and why:
- **Chat stays plain vLLM.** Glimmer runs the production-tuned layer `compose/glimmer-gptq.yaml` (+ `glimmer-gptq-draft.yaml` in the two-card
  profile). Open WebUI and OpenCode call it as an ordinary OpenAI server. No adapter, proxy or patch layer around it.
- **Images go through llama-swap** (mostlygeek/llama-swap v285, MIT): it already routes `/v1/images/generations` and `/v1/images/edits`, lists
  models at `/v1/models` with a per-model `status` (`loaded`/`unloaded`), starts a model on first request (`cmd` + `cmdStop` for Docker),
  unloads after `ttl`, and decides what may share a GPU with its **capacity router** (pools such as `gpu0` with per-model `capacities`, `evict_cost`).
- **Video goes through a thin gateway** because (a) llama-swap does not route `/v1/videos` (route list in `internal/server/server.go`); its
  `/upstream/<model>/<path>` passthrough does start the model; (b) Open WebUI's video connection makes an async job and polls it
  (`routers/videos.py`: `POST /videos`, `GET /videos/{id}` until `completed|succeeded|failed`, `GET /videos/{id}/content`), and between polls
  llama-swap sees no request in flight, so its planner may evict the video model mid-job ("prefer plans that keep every model with requests in
  flight", groups-and-matrix guide). The gateway keeps one `POST /v1/videos/sync` open through `/upstream/<id>/v1/videos/sync` for the whole job,
  so the model is in flight, and (unless M5 shows vLLM-Omni's `/v1/videos` takes `seconds` and `size` natively, `videos_api.md` lines 62-63) turns them into
  `num_frames` (8k+1 at the model's fps) and `width`/`height` (multiples of 32), as the LTX-2.5 pipeline expects (recipe `recipes/LTX/LTX-2.5.md`,
  "Constraints"); test the native form first and drop the conversion if it works. It also serves the status feed (section 6).
- **Speech later** rides llama-swap's existing `/v1/audio/speech` route (section 10); nothing in this design is image/video specific except the
  two connection types Open WebUI itself has.

## 2. Services, containers, ports (compose project name pinned to `run_openwebui`)

| Service (compose) | Container | Image | Host port | Network | GPU | Restart | Owner lane |
|---|---|---|---|---|---|---|---|
| `open-webui` | `hearth-webui` | `${HEARTH_WEBUI_IMAGE:-hearth-webui:v0.14.3-hearth.1}` built locally, `pull_policy: never` | `${HEARTH_BIND_ADDR:-127.0.0.1}:${HEARTH_PORT:-8010}` -> 8080 | oi_net | none | unless-stopped | A |
| `vllm-glimmer-gptq` | `vllm-glimmer-gptq` | existing layer, unchanged image | 127.0.0.1:8018 -> 8000 | oi_net | 0 | unless-stopped (Hearth overlay) | A (overlay only) |
| `docling` | `docling` | `ghcr.io/docling-project/docling-serve-cu13:v1.43.0` (pin by digest) | 127.0.0.1:5001 | oi_net | 0 | unless-stopped | A |
| `tika` | `tika` | `apache/tika:<pinned>-full` | 127.0.0.1:8009 -> 9998 | oi_net | none | unless-stopped | A |
| `hearth-swap` | `hearth-swap` | `hearth-swap:v285` built from `hearth/swap/Dockerfile` | 127.0.0.1:8031 -> 8080 (owner UI only) | oi_net | starts containers | unless-stopped | B |
| `hearth-gateway` | `hearth-gateway` | `hearth-gateway:0.1.0` built from `hearth/gateway/` | 127.0.0.1:8032 -> 8000 | oi_net | none | unless-stopped | B |
| (started by llama-swap) | `hearth-m-<model-id>` | `vllm/vllm-omni:v0.35.0rc1` | none | `run_openwebui_oi_net` | per registry | `--rm` | B |

Every service: `container_name`, `TZ: America/New_York`, json-file logs 50m x 3, healthcheck, label `com.centurylinklabs.watchtower.enable=false`
(watchtower runs on this host and must never replace a pinned image). `vllm-gemma4-e4b` lives in the optional overlay `compose/gemma4-e4b.yaml` (GPU from an env var, `restart: "no"`), never part of the Hearth
base; `scripts/hearth.sh` always names its services.

**After a reboot** (owner decision D3) Docker starts every `unless-stopped` service by itself: Glimmer, Docling, Tika, Open WebUI, `hearth-swap`,
`hearth-gateway`, all on GPU 0 (nothing on GPU 2 until OpenTranscribe agrees, section 7). Healthchecks plus `depends_on: condition: service_healthy`
(Open WebUI after Docling; the gateway after `hearth-swap`) make "ready" true without a person; model containers start on first request.

## 3. Repository layout (run_openwebui, branch `feat/hearth`)

| Path | What | Lane |
|---|---|---|
| `docker-compose.yaml` | base: `name: run_openwebui`, `open-webui` becomes Hearth's build, `docling` cu13 on GPU 0, `tika` pinned, localhost binds; `vllm-gemma4-e4b` removed from it | A |
| `compose/gemma4-e4b.yaml` | the moved Gemma E4B service, optional overlay (decision D5) | A |
| `compose/hearth.yaml` | Hearth overlay: open-webui env (section 5), Glimmer restart policy, `OPENAI_API_BASE_URLS` = Glimmer only | A |
| `compose/hearth-studio.yaml` | `hearth-swap`, `hearth-gateway` | B |
| `hearth/registry.yaml`, `hearth/registry.schema.json` | the model registry (section 4) | B |
| `hearth/swap/Dockerfile`, `hearth/gateway/` (pyproject, `hearth_gateway/` package, Dockerfile) | images | B |
| `hearth/generated/` (git-ignored) | `llama-swap.yaml`, `webui-connections.json`, `profile.env`, `availability.json`, written by the render step | B |
| `hearth/webui/tools/<id>.py`, `<id>.valves.json` | Open WebUI workspace tools | D |
| `hearth/webui/models/<id>.json` | Open WebUI workspace model presets (`ModelForm` body) | D |
| `scripts/hearth.sh` | `up`, `down`, `status`, `models`, `render`, `build`, `configure`, `logs` | B (calls A's scripts by these exact names) |
| `scripts/hearth_render.py` | registry -> generated files and `docs/hearth_models.md` | B |
| `scripts/hearth_webui_build.sh` | `git archive <ref> \| docker build -` of the Open WebUI clone | A |
| `scripts/hearth_configure.py` | applies generated + `hearth/webui/` files through Open WebUI's admin API | A |
| `scripts/hearth_fork_check.sh` | does our branch still rebase onto a newer Open WebUI tag | A |
| `scripts/hearth_family_test.py` | Playwright run of the family test with screenshots | A |
| `tests/hearth/unit/` (lane checks) and `tests/hearth/wave/` (marker `wave`, coordinator only) | pytest; `pytest.ini` and `[tier.wave]` are made in W0, lanes only append paths | B, D |
| `docs/HEARTH.md` (A), `docs/HEARTH_SERVING.md` (B), `docs/hearth_chat_tools.md` (D), `docs/hearth_models.md` (generated) | docs | as shown |

Open WebUI fork (`/mnt/nvm/repos/open-webui`, branch `feat/media-gallery` from tag v0.14.3): Lane C only; see `C_gallery.md`. One `node_modules`
(Node 22) and, if the fork's Python files need checks, one `.venv` (ruff, py_compile) at `/mnt/nvm/repos/open-webui/` are shared by all agents;
worktrees link them (decision D2). The full backend runs only in the container.

## 4. The model registry (`hearth/registry.yaml`)

One file drives the llama-swap config, the Open WebUI connections, the gateway, the status feed and the docs table. Adding a model (TTS later)
is one entry. JSON Schema in `hearth/registry.schema.json`; `scripts/hearth_render.py --check` validates it and fails on unknown keys.

```yaml
version: 1
models_root: /mnt/nas/ai/models          # HEARTH_MODELS_ROOT overrides
active_profile_env: HEARTH_PROFILE       # one-card (default) | two-card
defaults: {image: flux-3-image-klein, video: ltx-2.5-distilled}
profiles:
  one-card:
    glimmer: {layers: [glimmer-gptq], gpu_util: 0.74, max_len: 262144, max_seqs: 8}       # measured (section 7)
    docling: {gpu: 0, budget_mb: 4096}
    pools: {gpu0: 15360}
  two-card:
    glimmer: {layers: [glimmer-gptq, glimmer-gptq-draft], gpu_util: 0.86, max_len: 131072, max_seqs: 16}
    docling: {gpu: 0, budget_mb: 4096}
    pools: {gpu2: 46080}
models:
  flux-3-image-klein:
    name: FLUX.3 Image Klein
    kind: image                 # chat | image | video | speech | transcription | embedding | document
    route: swap                 # swap = llama-swap OpenAI route; gateway = video adapter; static = not started by Hearth
    engine: vllm-omni           # selects the cmd template in hearth_render.py
    weights: image/flux-3-image-klein/3b767ff9b5261d71645e2ec49d87d298d955238d
    licence: FLUX Kommunity (home use)
    serve_args: []
    extra_mounts: []            # [{host: <path under models_root>, container: <path>}], e.g. the LTX sidecars
    env: {}                     # extra `-e` values for the container
    measured: false             # true once the wave filled vram_mb and expected_load_s
    defaults: {size: 1024x1024}
    ttl_s: 600
    evict_cost: 10
    expected_load_s: null       # filled from wave measurements
    placement:
      one-card: {pool: gpu0, gpu: 0, vram_mb: 15360, extra_args: ['--diffusion-offload-config', '{"mode":"module","components":["text_encoder"]}']}
      two-card: {pool: gpu2, gpu: 2, vram_mb: 20480, extra_args: []}
  ltx-2.5-distilled:
    kind: video
    route: gateway
    video: {fps: 24, frame_rule: 8k+1, size_multiple: 32, default_size: 960x544, default_seconds: 5, max_seconds: 10}
    # ... placement as above; a placement may be absent: the model is then "unavailable" in that profile
```

Entries at plan time (ids are also the vLLM `--served-model-name` and llama-swap model ids): `muse-glimmer-gptq` (chat, static),
`docling` (document, static), `flux-3-image-klein`, `flux-2-klein-4b`, `flux-2-klein-9b`, `flux-2-dev`, `qwen-image-2512` (image, swap),
`ltx-2.5-distilled` (video, gateway, `LTX2DistilledOneStagePipeline`). Weights revisions are the ones in `models/image-video-*.manifest` and
`models/image-flux2-noncommercial.manifest`; `flux-2-dev`, `ltx-2.5-diffusers` and `ltx-2.5-sidecars` were still downloading on 2026-12-20.

Render rules: a model is started by llama-swap only if it has a placement in the active profile, its `vram_mb` fits the pool, and its weights
folder has a `<rev>.sha256` beside it (download finished). The render step writes the result to `hearth/generated/availability.json`
(id, available, reason) so the gateway needs no access to the models root. Otherwise the status feed reports it `unavailable` with the reason.
Image connections list only available models. The **video connection always lists every video entry**, so the `generate_video` tool never
shows a raw "model not found": the gateway fails the job with `{"error": {"message": <friendly reason>}}` such as "video needs the second GPU".
A registry weights path that does not exist yet (today `image/flux-2-dev`) is simply `unavailable`.

## 5. Environment variables

Secrets live in `.env` (git-ignored, written by the owner; no agent reads it). Lane A adds every name below to `.env.example` with a placeholder.

| Name | Used by | Value / default |
|---|---|---|
| `WEBUI_SECRET_KEY`, `WEBUI_ADMIN_EMAIL`, `WEBUI_ADMIN_PASSWORD`, `WEBUI_ADMIN_NAME` | open-webui (admin created on first boot), configure script (sign-in) | secret |
| `HEARTH_API_KEY` | llama-swap `apiKeys: ["${env.HEARTH_API_KEY}"]`, gateway, Open WebUI connection keys, tool valve | secret |
| `HEARTH_PROFILE` | render, hearth.sh, gateway | `one-card` |
| `HEARTH_BIND_ADDR`, `HEARTH_PORT`, `HEARTH_PUBLIC_URL` | open-webui port and `WEBUI_URL` | `127.0.0.1`, `8010`, `http://localhost:8010` |
| `HEARTH_WEBUI_IMAGE`, `HEARTH_WEBUI_REF` | build | `hearth-webui:v0.14.3-hearth.1`, `feat/media-gallery` |
| `HEARTH_DATA`, `HEARTH_MODELS_ROOT` | compose binds | `/mnt/nas/apps/hearth`, `/mnt/nas/ai/models` |
| `DOCKER_GID` | hearth-swap `group_add` | host `docker` group id |
| `HEARTH_CACHE_ROOT` | model containers' vLLM cache mount | `${HEARTH_DATA}/cache` |

Open WebUI settings set by `compose/hearth.yaml` (names verified in `backend/open_webui/config.py` and `env.py` of v0.14.3; env values seed the
database on the first boot only, later the database wins, `models/config.py` `seed_defaults`): `WEBUI_NAME=Hearth`, `ENABLE_SIGNUP=true`,
`DEFAULT_USER_ROLE=pending`, `ENABLE_OLLAMA_API=false`, `OPENAI_API_BASE_URLS=http://vllm-glimmer-gptq:8000/v1`, `OPENAI_API_KEYS=EMPTY`,
`DEFAULT_MODELS=hearth`, `DEFAULT_PINNED_MODELS=hearth`, `ENABLE_IMAGE_GENERATION=true`, `ENABLE_IMAGE_EDIT=false`, `ENABLE_IMAGE_PROMPT_GENERATION=false`,
`ENABLE_VIDEO_GENERATION=true`, `USER_PERMISSIONS_FEATURES_IMAGE_GENERATION=true`, `USER_PERMISSIONS_FEATURES_VIDEO_GENERATION=true`,
`VIDEO_GENERATION_TIMEOUT=1800`, `VIDEO_GENERATION_POLL_INTERVAL=5`, `AIOHTTP_CLIENT_TIMEOUT=1200` (default 300 s is shorter than a cold
image-model load through llama-swap; `utils/session_pool.py`), `CONTENT_EXTRACTION_ENGINE=docling`, `DOCLING_SERVER_URL=http://docling:5001`,
`DOCLING_API_TIMEOUT=300`, `TIKA_SERVER_URL=http://tika:9998`. Image and video **connections** have no env form in v0.14.3 (only the legacy
single-engine settings migrate once, `utils/images/connections.py migrate_legacy_image_config`), so they are applied by `scripts/hearth_configure.py`.

## 6. Status feed and the loading state

Two sources, both read-only, both general (not image/video special cases):
1. **Per-connection model status** in `GET <connection-url>/models`: llama-swap v285 sends `"status": {"value": "loaded"|"unloaded"}` (an
   object, `internal/server/api.go handleListModels`) and says `loaded` for a model still starting, so it only tells "cold or not". The gateway's
   `/v1/models` sends the same object shape for video models (`status.value`). Lane C's Open WebUI change normalises both forms (object or plain
   string), reads the field when a generation starts and shows "Loading <model> on the GPU, the first one takes longer" instead of a silent
   wait, then an elapsed-time status every 10 s until done. Servers without the field get the elapsed-time status only. "Loading" proper comes
   from source 2 (`state`), not from this field.
   One-card caveat: llama-swap queues a request when serving it would stop a busy model, so an image asked during a 5-30 minute video waits
   (past `AIOHTTP_CLIENT_TIMEOUT=1200` it errors). The feed marks the video `busy: true` and Lane C's status line says "busy making a video";
   the wave checks it (W5).
2. **The Hearth model-status feed**, `GET http://hearth-gateway:8000/v1/hearth/status` (bearer `HEARTH_API_KEY`), cached 2 s, each source
   polled with a 2 s timeout:

```json
{"profile": "home", "updated_at": 1766300000,
 "pools": [{"name": "gpu2", "gpu": 2, "limit_mb": 46080, "used_mb": 20480}],
 "models": [{"id": "flux-3-image-klein", "name": "FLUX.3 Image Klein", "kind": "image", "state": "ready",
             "gpu": 2, "vram_mb": 20480, "expected_load_s": null, "since": 1766299900, "busy": false,
             "available": true, "reason": null, "source": "llama-swap",
             "capabilities": ["text-in-image", "editing", "multi-reference"],
             "summary": "Distilled 5.6B model that makes and edits pictures from words.",
             "best_for": "Everyday pictures, posters and signs with words in them; the default.",
             "vram_gb": 19, "licence": "FLUX Kommunity (home use)", "home_use_only": true,
             "voices_endpoint": null}]}
```

Every model carries every key above (`null` or `[]` when unknown). `kind` is `chat | image | video | speech | transcription | document | embedding`.
`state` is one of `stopped | loading | ready | unloading | unavailable | error`; llama-swap's `/running` states map
`starting->loading`, `ready->ready`, `stopping->unloading`, `shutdown->error`, absent->`stopped`. `capabilities` use one vocabulary defined in
`hearth/registry.schema.json` (speech `voice-cloning streaming multilingual expressive multi-speaker long-form low-latency`; image
`text-in-image editing multi-reference photoreal fast`; video `text-to-video image-to-video audio long-clip hd`; transcription `timestamps
diarization multilingual streaming`) and `best_for` is one line the chat model may quote. Static models (`muse-glimmer-gptq`, `docling`) are
probed on their `/health`. Speech and transcription entries (`route: static`) carry a `status_url`; the gateway reads that feed (OpenSpeakers
`GET /v1/status`, with its states `idle loading loaded unloading failed` mapped to ours), matches models by id, lists models the service
reports that the registry lacks, and never hardcodes the list. `voices_endpoint` is `/v1/hearth/models/{id}/voices` for speech models: the
gateway passes through the service's live voice list (built-in and cloned) from the entry's `voices_url`.
Control: `POST /v1/hearth/models/{id}/load` (fires the llama-swap upstream health request in the background, answers 202) and
`POST /v1/hearth/models/{id}/unload` (llama-swap `POST /api/models/unload/{id}`; 409 while the gateway has a job running on it).

## 7. GPU memory budget (GPU 0 = RTX A6000, 49140 MiB; GPU 2 only in `two-card`, only when OpenTranscribe releases it)

Target home layout (decision D4): Glimmer on GPU 0, video generation on GPU 2 (`two-card`). GPU 2 belongs to OpenTranscribe, who has priority:
the coordinator asks over relay for a window and a yield rule, and nothing of Hearth runs on GPU 2 until they agree (Q5). `one-card` stays the
tested starting point and the fallback for a household with one GPU.

| Item | one-card (GPU 0) | two-card | Source of the number |
|---|---|---|---|
| Glimmer GPTQ INT4 weights | 21 GB (19.6 GiB) | 21 GB (GPU 0) | repo `CLAUDE.md`, folder size |
| DFlash drafter | off | 5.5 GB | `compose/glimmer-gptq-draft.yaml` comment |
| Glimmer total (`--gpu-memory-utilization`) | 0.74 x 49140 = 36364 MiB (35.5 GiB); measured: weights 21.25 GiB, KV 5.09 GiB = 332,975 tokens, 1.27x concurrency at 262,144 tokens (0.55 failed: KV -2.68 GiB; 0.66 gave 180,972 tokens) | 0.86 = 42260 MiB (41.3 GiB), 131072 ctx: **to measure** (0.94 is the measured working value alone) | vLLM log line "GPU KV cache size" |
| Docling (cu13) | 4 GB budget, **to measure**; docling-serve has no hard VRAM cap setting (configuration.md read), so it is bounded by `DOCLING_SERVE_ENG_LOC_NUM_WORKERS=1` and batch sizes | same, GPU 0 | repo README table "~4 GB" |
| Reserve | about 2 GiB (Glimmer settles at 27682 MiB after its 36364 MiB start-up peak, + 4096 Docling + 15360 pool = 47138 of 49140); Glimmer must start while no image model is loaded, because its start-up peak needs 36 GiB free | 2.7 GB | arithmetic; all figures here marked GB are GiB where a MiB figure is given |
| Image/video pool (llama-swap capacity) | `gpu0: 15360` MiB, one model at a time | `gpu2: 46080` MiB | arithmetic |
| FLUX.3 Image Klein | text encoder offloaded, expect 13-15 GB, **to measure** | BF16 ~19 GiB | vLLM-Omni recipe: ~19 GiB on GB200, `vram_minimum_gb: 24` |
| FLUX.2 klein 4B | ~8 GB with CPU offload | ~16 GB, **to measure** | recipe: 7.7 GiB with offload (Arc B70) |
| FLUX.2 klein 9B, FLUX.2 dev, Qwen-Image-2512 | layerwise offload, **to measure**; may be `unavailable` | Qwen BF16 peaks ~59 GiB on A800: offload still needed | recipes; `cpu_offload.md` lists Flux2 and QwenImage for model and layerwise offload |
| LTX-2.5 distilled one-stage | layerwise DiT + module text-encoder offload, ConvVAE, VAE tiling, **to measure** (M4) | same flags, more room | recipe: Ampere not listed, so a measurement, not a known incompatibility; 16.3 GiB peak with fp8 + layerwise offload at 768x512x17 frames (Arc B70); BF16 is large but the A6000 has 48 GB (card minimum 32 GB) |

Degrades as: chat, documents and one small image model always (one card); big image models and video only if their measured peak fits the
pool, else marked "needs the second GPU"; with GPU 2 free (`HEARTH_PROFILE=two-card`) every model runs at full precision on GPU 2 while Glimmer
gets its drafter and full context back. A smaller GPU is a new profile in the registry, not new code.

**Glimmer shared by Open WebUI and OpenCode**: one vLLM server, continuous batching, first-come scheduling, `--max-num-seqs` slots,
chunked prefill (`--max-num-batched-tokens 8192`) so a long agent prefill interleaves with chat decoding, prefix caching on (agents resend the
whole history; 98% hits measured). When KV is full vLLM preempts the newest request (it waits, it does not fail). OpenCode's `limit.context`
must equal the server `--max-model-len` (262144 in `one-card`, 131072 in `two-card`), see `docs/serving_for_coding_agents.md`. The wave measures
chat latency while an OpenCode-sized prompt runs. OpenCode's own sessions are not shown inside Open WebUI; chat, image and video results are.

## 8. How llama-swap starts containers (decision)

llama-swap runs **in a container** (`hearth-swap`) with `/var/run/docker.sock` mounted, the Docker CLI inside, a non-root user with
`group_add: ${DOCKER_GID}`, the directory `hearth/generated/` mounted read-only (a single-file mount keeps the old inode after an atomic rewrite, so `-watch-config`
would never see a change). Each model: `cmd: docker run --rm --init --pull never -e HF_HUB_OFFLINE=1 --name hearth-m-<id>
--network run_openwebui_oi_net --gpus device=<gpu> --ipc host --log-opt max-size=50m --log-opt max-file=3 --label hearth.model=<id>
--label com.centurylinklabs.watchtower.enable=false -v <weights>:/model:ro -v ${HEARTH_CACHE_ROOT}:/root/.cache/vllm <registry extra_mounts and env> vllm/vllm-omni@sha256:<digest> vllm serve /model --omni --gpu-memory-utilization <explicit per model>
--served-model-name <id> --port 8000 <args>` (a W3 `docker pull` fetches the image and pins its digest; LTX adds
`--model-class-name LTX2DistilledOneStagePipeline`, the ConvVAE `--stage-overrides '{"0":{"extras":{"ltx2_use_conv_vae":true}}}'` and a second mount
for the conv VAE from `video/ltx-2.5-sidecars`; `HEARTH_CACHE_ROOT` is added to section 5), `proxy: http://hearth-m-<id>:8000`, `cmdStop: docker stop -t 30 hearth-m-<id>`, `unloadTimeout: 45`
(ttl guide: Docker needs `cmdStop`). Trade-off: access to the Docker socket is root on the host. Accepted because a host process would need the
same `docker` group (equally root), plus a bind on the bridge address; here llama-swap only runs the commands in its read-only config, its port
is on `oi_net` and 127.0.0.1 only, every API call needs `HEARTH_API_KEY`, and Open WebUI is the only service on the LAN. `hearth.sh up` removes
stale `label=hearth.model` containers first (a killed llama-swap leaves its `docker run` children running).

## 9. Auth and exposure

LAN reaches only Open WebUI (`HEARTH_BIND_ADDR`, the owner sets the server's LAN address). Accounts: the admin from `WEBUI_ADMIN_*` on first
boot; family members sign up and the admin approves (`DEFAULT_USER_ROLE=pending`). Users see image and video tools (permissions on) and their own
media only. llama-swap, the gateway, Glimmer, Docling and Tika bind 127.0.0.1 on the host and are reached by container name on `oi_net`.
Model containers publish nothing. Never a LAN IP in a committed file (`<server-ip>` placeholder; the public-repo hook enforces it).

## 10. Later: TTS via OpenSpeakers (slot only, not planned here)

Open WebUI's TTS speaks the OpenAI speech API: `POST <AUDIO_TTS_OPENAI_API_BASE_URL>/audio/speech` (`routers/audio/__init__.py`) with
`AUDIO_TTS_ENGINE=openai`, `AUDIO_TTS_MODEL`, `AUDIO_TTS_VOICE`. llama-swap already routes `/v1/audio/speech` and `/v1/audio/voices`. So a
speech model is one registry entry `kind: speech`: either `route: swap` (a container serving `/v1/audio/speech`, e.g. a vLLM-Omni speech
model) or `route: static` with `base_url` and `status_url` for an OpenSpeakers deployment once it offers that endpoint. OpenSpeakers' job events
(`queued`, `loading`, `generating`, `complete`, `failed`, its CLAUDE.md) map to the status feed states. Its cleanup is a separate session.
Better RAG is also later: the hook is Open WebUI's `RAG_EMBEDDING_ENGINE=openai` pointing at an embedding registry entry, or an external retriever.

## 11. Measured only, not decidable on paper

KV tokens for Glimmer at 0.86 (0.55, 0.66, 0.74 measured); Docling peak; each image model's cold-load time and peak with each offload mode; how LTX-2.5 runs
on an A6000 (not known to be incompatible; the risks are the NATTEN kernel with CUDA 13, so the ConvVAE override is used, the offload mode, and BF16
size) and
whether vLLM-Omni finds the LTX sidecars offline (`HF_HUB_OFFLINE=1`); whether FLUX.3 accepts `/v1/images/edits`; chat latency under an agent.

Sources read for this contract: Open WebUI v0.14.3 source (paths cited inline); docs.openwebui.com/features/images and /features/images/video;
open-webui/docs `reference/plugins/tools.mdx`, `events-and-ui.mdx`; llama-swap README, `docs/config.example.yaml`, kb guides
(upstream-passthrough, client-compatibility-and-loading-feedback, ttl-and-unloading, container-security, capacity-and-queues, groups-and-matrix),
`internal/server/api.go`; vLLM-Omni v0.35.0rc1 `recipes/LTX/LTX-2.5.md`, `recipes/models/black-forest-labs/flux-3-image-klein.yaml`,
`examples/online_serving/flux3/`, `recipes/black-forest-labs/FLUX.2-klein.md`, `recipes/Qwen/Qwen-Image-2512.md`, `docs/serving/videos_api.md`,
`image_generation_api.md`, `image_edit_api.md`, `docs/configuration/gpu_memory_utilization.md`, `docs/user_guide/diffusion/cpu_offload.md` and
`offloader/module_offload.md`; docling-serve `docs/deployment.md`, `docs/configuration.md`, `deploy-examples/compose-nvidia.yaml`.
Not read: vLLM-Omni `docs/serving/README.md` beyond its file list (fetched, not needed), the vLLM-Omni LTX2 pipeline source (Lane B reads it).
