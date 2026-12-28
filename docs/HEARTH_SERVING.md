# Hearth serving: image, video, speech, transcription and audio models

Lane B of Hearth. One registry file (`hearth/registry.yaml`) drives everything below; `scripts/hearth_render.py` turns it into the files each service reads, and `scripts/hearth.sh` starts and stops the stack. The interface contract is `docs/design/hearth_lanes/00_contract.md`; the model table is `docs/hearth_models.md` (generated).

## How swapping works

```text
Open WebUI --images--> hearth-swap (llama-swap v285) --docker run--> hearth-m-<id>  (vLLM-Omni, one model)
           --video---> hearth-gateway --one open POST /upstream/<id>/v1/videos/sync--> hearth-swap --> hearth-m-<id>
           --speech--> OpenSpeakers (its own loading; Hearth reads its status feed and voice list)
 chat tool --audio---> OpenAudio (clean, separate, diarize, transcribe; its own models and GPU; Hearth reads its status feed)
```

- llama-swap starts a model on the first request, unloads it after `ttl_s` of quiet, and decides which models may share a GPU with the capacity router (`routing.router.use: capacity`, pools such as `gpu0`, per-model `capacities` and `evict_cost`; llama-swap docs `config.example.yaml` and `kb/guides/routing/capacity-and-queues.md`, `kb/guides/model-runtime/ttl-and-unloading.md`).
- Docker needs `cmdStop` (a plain stop only ends the `docker run` client); `unloadTimeout: 45` gives `docker stop -t 30` time to finish.
- llama-swap does not route `/v1/videos`. Open WebUI creates a video job and polls it, and between polls llama-swap sees no request, so its planner could evict the model mid-job. The gateway keeps one `/v1/videos/sync` call open through `/upstream/<id>/...` for the whole job, so the model is "in flight".
- Jobs live in the gateway's memory: the work is one upstream wait, not CPU work, Open WebUI copies the result at once, and a restart fails the open jobs (Open WebUI reports them). Celery would add Redis for no gain. Limits: queue of 4 per model (429 with `Retry-After: 60`), 64 records, files removed after an hour or above 20 files, directory emptied at start.

### The model container command (rendered into `llama-swap.yaml`)

```text
docker run --rm --init --pull never -e HF_HUB_OFFLINE=1 --name hearth-m-<id> --network run_openwebui_oi_net
  --gpus "device=<gpu>" --ipc host --log-opt max-size=50m --log-opt max-file=3
  --label hearth.model=<id> --label com.centurylinklabs.watchtower.enable=false
  -v <models_root>/<weights>:/model:ro -v ${env.HEARTH_CACHE_ROOT}/<id>:/root/.cache/vllm
  [extra_mounts] [env]  vllm/vllm-omni@sha256:<digest>
  vllm serve /model --omni --gpu-memory-utilization <vram_mb / card MiB, rounded up to 0.01>
  --served-model-name <id> --port 8000 <serve_args> <placement extra_args>
```

The image is addressed by digest (the one recorded when W0 pulled it); `--pull never` means a missing image fails fast and never downloads at run time. With GPU leases on, the same command runs under `hearth-model-run` with `@GPU@` and `@GPU_UTIL@` in place of the device and the memory fraction (section "GPU leases").

## What the vLLM-Omni v0.35.0rc1 image contains (read from the image, no GPU)

Paths are inside `/usr/local/lib/python3.12/dist-packages/vllm_omni/`.

- Serve entry: `entrypoints/cli/serve.py` defines `--diffusion-offload-config` (JSON, `mode: module` or layerwise) and `--vae-use-tiling`; `config/stage_config.py` defines `vae_use_tiling`, `enable_cpu_offload`, `enable_layerwise_offload`, `gpu_memory_utilization` and the `--stage-overrides` mapping.
- Routes: `GET /health` (`entrypoints/openai/api_server.py` line 2328) and `POST /v1/videos/sync` (line 3503).
- Native `seconds` and `size`: `size` is parsed to width and height by the server, but `seconds` becomes `int(seconds * fps)` (`entrypoints/openai/protocol/videos.py`, `resolve_video_params`), which is not `8k+1`; LTX-2.5 needs `8k+1` frames, so the gateway keeps the seconds-to-`num_frames` conversion and sends `width`, `height`, `fps` too.
- LTX-2.5 files offline: `diffusion/models/ltx2/ltx2_components.py` looks for each sidecar at `<model dir>/<filename>` first and only then asks the Hub (which fails with `HF_HUB_OFFLINE=1`). The distilled one-stage pipeline needs no `latent_upsampler` (only the two-stage profile lists it). The ConvVAE (`ltx2_use_conv_vae`) is the `vae/` folder that the Diffusers checkpoint already holds; the NATTEN-based DiffVAE is `diffusion_decoder/`. So the registry entry needs no sidecar mount; a two-stage pipeline would add the files of `video/ltx-2.5-sidecars` as `extra_mounts` under the same relative names.
- Still to measure in the wave: how `--gpu-memory-utilization` applies to diffusion models, each model's peak and cold-load time, and LTX-2.5 on an RTX A6000.

## Profiles and memory

Profiles live in `hearth/registry.yaml`; `HEARTH_PROFILE` picks one (default `one-card`). The chat column applies only with `HEARTH_LOCAL_CHAT=1`: without it Glimmer is not started, `scripts/hearth.sh up` does not check its card, and the chat runs on Claude (`HEARTH.md`, "The chat model"). A model with `enabled_by` in the registry is shown as unavailable while that setting is not 1.

| Profile | Chat | Images and video | Speech and transcription |
|---|---|---|---|
| `one-card` | Glimmer on GPU 0 (`gpu_util` 0.74, 262144 context) | pool `gpu0` of 15360 MiB | `kokoro`, `f5-tts` on GPU 0; `whisper-1` on the CPU |
| `two-card` | Glimmer with drafter on GPU 0 (`gpu_util` 0.86, 131072 context) | pool `gpu2` of 40960 MiB | not placed |
| `home` | Glimmer on GPU 0 (`gpu_util` 0.74, 262144 context) | pool `gpu2` of 40960 MiB | `kokoro`, `vibevoice`, `f5-tts`, `qwen3-tts`, `fish-speech-s2`, `whisper-1` on GPU 1 |

`one-card` runs one image or video model at a time. OpenSpeakers serves speech and transcription and loads those models itself; the registry records where they run, and a model a profile does not place is shown as unavailable.

GPU 1 and GPU 2 belong to OpenTranscribe by default (decision D4, D7). The yield rule stays: `scripts/gpu_yield_watchdog.sh <container> <gpus>` stops a container when another project's process appears on its GPUs, and relay mail asking for a GPU also means stop; the wave decides how it is attached to the `hearth-m-*` containers (they are started by llama-swap, so the watchdog is started per container).

All placement numbers are starting values from the contract (`measured: false`); the wave fills `vram_mb`, `expected_load_s` and `measured: true`. A model is `unavailable` in a profile when it has no placement, its memory does not fit the pool, or its weights folder has no `<rev>.sha256` beside it (download unfinished). Video then says "video needs the second GPU" and the gateway fails a job with that text instead of "model not found".

## GPU leases (optional)

With `HEARTH_GPU_LEASE_DIR` set (in `.env` or the environment), image and video models no longer start on the placement's fixed GPU. They take a lease from the shared gpu-lease tool (open-suite `tools/gpu-lease/gpu_lease.py`, Python stdlib, one flock-guarded state folder used by every app on the server) and start on the GPU it returns. That is the GPU among the profile's `lease_gpus` with the most free memory (from `nvidia-smi`, minus leases granted but not yet loaded). OpenSpeakers and OpenAudio workers use the same tool, and OpenTranscribe can `reserve` GPUs, after which everyone leaves them. With the variable empty, the rendered command and the image's behaviour are as before.

- llama-swap has no per-model start hook (v285: `hooks` has only `on_startup`). It runs `cmd` directly, split with POSIX shlex in its own process group; on unload it runs `cmdStop`, waits `unloadTimeout` and then SIGKILLs the group (`internal/config/commands.go`, `internal/process/process_command.go`). So the rendered `cmd` becomes `hearth-model-run --holder hearth:<id> --mib <vram_mb> --gpus <lease_gpus> --container hearth-m-<id> --ready-url http://hearth-m-<id>:8000/health -- docker run ... --gpus "device=@GPU@" ... --gpu-memory-utilization @GPU_UTIL@ ...`.
- `hearth-model-run` (`hearth/swap/hearth_model_run.py`, in the swap image) acquires the lease, waiting up to 60 s for room. With no room, or the GPUs reserved, it exits with the tool's code and no container starts, so the request fails as a failed start. Otherwise it puts the GPU's UUID and `vram_mb / card` (rounded up to 0.01) in place of the placeholders and runs `docker run` as its child. It renews every 40 s, marks the lease loaded once `/health` answers, and releases the lease when `docker run` returns (`cmdStop`, a crash or a yield). If llama-swap SIGKILLs it, the lease lapses after 120 s, and until then the container's memory still shows in `nvidia-smi`.
- When a renewal answers "reserved" (another app, normally OpenTranscribe, reserved that GPU) or "lease gone", it runs `docker stop -t 30 hearth-m-<id>` itself. llama-swap then sees the model stop, and the next request starts it again on a GPU that has room.
- `compose/hearth-gpu-lease.yaml` (added by `scripts/hearth.sh` when the variable is set) mounts the tool read-only at `/opt/gpu-lease` and the state folder at `/var/lib/gpu-lease`. It gives `hearth-swap` the NVIDIA `utility` capability only (nvidia-smi and NVML, no CUDA compute; NVIDIA Container Toolkit, docker-specialized configuration) and runs it as uid 10002 with the state folder's group. That is why the swap image is now based on the gateway's pinned `python:3.12-slim`: the Docker CLI and llama-swap are static binaries, and nvidia-smi needs glibc.
- While another app has GPU 2 reserved, use the `one-card` profile: its image and video settings offload enough to run on GPU 0 beside Glimmer. The `home` profile's models need 20 GiB or more, which GPU 0 does not have free, so requests fail until GPU 2 is released. Switching (`HEARTH_PROFILE=one-card scripts/hearth.sh up`) does not restart Glimmer.
- On by default on a machine that already has the tool: when `HEARTH_GPU_LEASE_DIR` is not set at all and `$HEARTH_SUITE_DIR` (default `/mnt/nvm/repos/open-suite`) holds `tools/gpu-lease/gpu_lease.py` and an initialised `state/gpus.json`, `scripts/hearth.sh` uses them, so a later `up` cannot silently drop back to fixed GPUs while other apps are leasing. Set `HEARTH_GPU_LEASE_DIR=` (empty) to turn leases off.
- Enable by hand: on the host run `GPU_LEASE_DIR=<state folder> python3 <tool folder>/gpu_lease.py init` once, set `HEARTH_GPU_LEASE_DIR` and `HEARTH_GPU_LEASE_TOOL` in `.env`, then `scripts/hearth.sh build` and `scripts/hearth.sh up`. `scripts/hearth.sh status` also prints the leases.
- Still placed by the registry: llama-swap's capacity pools (they cap what Hearth itself runs at once), the profile's `extra_args`, and the `gpu` the status feed shows.

One-card queueing: llama-swap queues a request when serving it would stop a busy model. An image asked during a 5 to 30 minute video waits (Open WebUI times out after `AIOHTTP_CLIENT_TIMEOUT`). The feed marks the video model `busy: true` so the interface can say "busy making a video".

## Docker socket

`hearth-swap` mounts `/var/run/docker.sock` and is in the host's `docker` group (`group_add: DOCKER_GID`): that is root-equivalent on the host. Accepted by the owner (D7). It only runs the commands in its read-only config, listens on `oi_net` and `127.0.0.1`, requires the API key on every request, and is not published to the LAN. `hearth.sh up` removes stale `label=hearth.model` containers because a killed llama-swap leaves its `docker run` children running.

## The status feed and the model fields

`GET /v1/hearth/status` (bearer `HEARTH_API_KEY`, cached 2 s, each source polled with a 2 s timeout):

```json
{"profile": "home", "updated_at": 1766300000,
 "pools": [{"name": "gpu2", "gpu": 2, "limit_mb": 40960, "used_mb": 20480}],
 "models": [{"id": "flux-3-image-klein", "name": "FLUX.3 Image Klein", "kind": "image", "state": "ready",
             "gpu": 2, "vram_mb": 20480, "expected_load_s": null, "since": 1766299900, "busy": false,
             "available": true, "reason": null, "source": "llama-swap",
             "capabilities": ["text-in-image", "editing", "multi-reference"],
             "summary": "...", "best_for": "Everyday pictures, posters and signs with words in them; the default.",
             "vram_gb": 19, "licence": "FLUX Kommunity (home use)", "home_use_only": true,
             "voices_endpoint": null}]}
```

- `kind`: `chat`, `image`, `video`, `speech`, `sound`, `transcription`, `audio-processing`, `document` (and `embedding`). `state`: `stopped`, `loading`, `ready`, `unloading`, `unavailable`, `error`. llama-swap states map `starting` to `loading`, `ready` to `ready`, `stopping` to `unloading`, `shutdown` to `error`, absent to `stopped`.
- `capabilities` come from one vocabulary defined in `hearth/registry.schema.json` and checked by `hearth_render.py --check`: speech `voice-cloning streaming multilingual expressive multi-speaker long-form low-latency`; image `text-in-image editing multi-reference photoreal fast`; video `text-to-video image-to-video audio long-clip hd`; transcription `timestamps diarization multilingual streaming`; audio-processing `denoise speech-enhancement separation text-prompted-isolation diarization speaker-embeddings overlap-detection speech-detection silence-trim split-at-pauses sound-event-tagging speech-emotion labelling transcription word-timestamps multilingual`. Add a word to the schema, never per model. `best_for` is one line the chat model can quote; `home_use_only` is true for licences that forbid commercial use.
- Speech entries use `route: static` and a `status_url`. The gateway reads that feed (OpenSpeakers `GET /v1/status`: `idle`, `loading`, `loaded`, `unloading`, `failed` map to `stopped`, `loading`, `ready`, `unloading`, `error`), matches models by id, and also lists models the service reports that the registry does not know, so the list is never hardcoded. A voice model the registry does not list has no placement, so it is shown with `available: false` and the reason. That feed lists no speech-to-text model, so the transcription entry (`whisper-1`) has no `status_url` and is judged by its `health_url`. The key for it is `OPENSPEAKERS_API_TOKEN` (the service's own `API_TOKEN`), named by the entry's `token_env`. Each rendered audio section carries its own service's key placeholder.
- With `HEARTH_AUDIO_ENGINE=shared`, the `shared_engine` block of `whisper-1` replaces its fields: `base_url` `http://ot-engine:8710/v1`, `token_env: HEARTH_ENGINE_KEY` (Hearth's client secret of OpenTranscribe's engine) and placement `gpu: null, vram_mb: 0` in every profile, because the engine's memory belongs to OpenTranscribe. A named client may not read `/info` or `/v2`, and `/readyz` needs no key, so the feed lists `/v1/models` with the key: that also shows a wrong key (401) or a refused route (403). See [Speech to text on the shared audio engine](HEARTH.md#speech-to-text-on-the-shared-audio-engine).
- OpenAudio is one `audio-processing` entry (`openaudio`, `route: static`, `status_url: http://openaudio-api:8080/v1/status`, no token, container network only). It stands for the whole service: `ready` while its status feed answers, `error` when it does not, `busy` while any of its models is busy. Its models (denoiser, separator, diarizer, transcribers, tagger) are not hardcoded; they come from the same feed and are listed as the service reports them, with kind `audio-processing`. OpenAudio manages its own GPU, so the placement in every profile is `gpu: null, vram_mb: 0` ("no GPU of ours" in `docs/hearth_models.md`) and it takes nothing from the pools. Placement `gpu: null` is accepted by the schema for this kind only. The chat tools that call it are in `docs/hearth_chat_tools.md`.
- Music and effects models are `sound` entries: `route: static`, `base_url` and `status_url` of OpenSoundRoom, `token_env: OPENSOUNDROOM_API_TOKEN`, one entry per model, and `defaults.music` and `defaults.sound_effect`. The service chooses and loads them on its own card, so the placement is `gpu: null, vram_mb: 0`, and the feed takes `gpu` and `limits` from the service. `licence` stays one string; `licence_info` holds the service's whole licence object.
- `GET /v1/hearth/models/<id>/voices` passes the service's live voice list through unchanged (`voices_url`, OpenSpeakers `GET /v1/audio/voices`: built-in and cloned voices).
- `POST /v1/hearth/models/<id>/load` answers 202 and warms the model through llama-swap; `.../unload` answers 409 while a video job runs on it, and 409 for models Hearth does not start (`static`).

- Image and video models keep `ttl_s: 600` (video 900): after 10 (video 15) minutes without a request llama-swap unloads them and the card is free again. While loaded they stay warm for the next picture or clip; GPU leases still yield to another app's reservation.

### Music and sound routes

`/v1/sound/*` (bearer `HEARTH_API_KEY`) passes OpenSoundRoom's job API through: `GET /operations`, `POST /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `GET /library/search`, `GET /outputs/{id}`. Only these routes exist. The gateway holds no job: a restart loses nothing. Requests are limited to 64 KiB, answers to 4 MiB, files to 512 MiB; `Range` and `Idempotency-Key` are passed on; the service's token is added by the gateway and never returned.

### Connection health

`GET /v1/hearth/connections` (same bearer key as the status feed) lists the services and apps the chat tools depend on, from the `connections:` section of `hearth/registry.yaml` (`id`, `name`, `kind` service or app, `health_url`, optional `expect_auth` and `model`, `used_by` tool ids). A connection with `model` is listed only while that model is available, so Glimmer's row is absent while it is off:

```json
{"checked_at": "2026-12-21T10:00:00Z",
 "connections": [{"id": "openaudio", "name": "OpenAudio (recordings)", "kind": "service", "state": "up",
                  "detail": null, "latency_ms": 12, "used_by": ["hearth_recordings"]}]}
```

- `state`: `up` (2xx within the limit), `degraded` (answered with 5xx, an unexpected status, 401 or 403 without `expect_auth`, or took over 2 s), `not_running` (connection refused or name not found: the app is simply not started), `down` (no answer within 3 s or another failure). With `expect_auth: true` a 401 or 403 counts as `up`. `detail` is one plain sentence; no URL, host, key or response body is ever returned.
- All probes run at the same time with a 3 s limit each, and the result is cached for 15 s (`connections_cache_s`), so refreshing the page cannot hammer the services. A failing probe never fails the request.
- Probe routes: Glimmer, Docling, OpenSpeakers, OpenAudio and the gateway `/health`; Tika `/tika`; llama-swap `/health` (`expect_auth`); OpenTranscribe `/health/live`; OpenProcessor `/live` (public, no sign-in).

`hearth/generated/webui-connections.json` has `images`, `videos` (bodies for Open WebUI's `/images/config/update` and `/videos/config/update`), and `speech` and `transcription` (`engine`, `url`, `key`, `model_ids`, `default_model`; null when no model of that kind can run in the profile) for the configure script.

## Adding a model

1. Add the weights to the model store with `scripts/archive_models.sh` (a `<rev>.sha256` file appears beside the folder when it is whole).
2. Add one entry under `models:` in `hearth/registry.yaml`: `kind`, `route`, `engine`, `weights`, `serve_args`, `capabilities`, `summary`, `best_for`, `licence`, `home_use_only`, and a `placement` per profile (a missing profile means "unavailable there"). Speech and transcription entries use `route: static` with `base_url`; a speech entry also has `status_url` and `voices_url`, a transcription entry a `health_url`; an audio-processing entry needs `base_url` and `status_url`.
3. `python3 scripts/hearth_render.py --check`, then `python3 scripts/hearth_render.py --docs` (rewrites `docs/hearth_models.md`), commit both, `scripts/hearth.sh up`. llama-swap watches its config file, so a running stack picks the change up.

Switching profile: set `HEARTH_PROFILE` in `.env` and run `scripts/hearth.sh up`; the glimmer layers, memory settings and pools all change together.

## Troubleshooting

- A model container name is already in use: `docker rm -f hearth-m-<id>`; `hearth.sh up` does it for every labelled container.
- A cold load is slow (minutes for the large video model): llama-swap waits up to `healthCheckTimeout` (900 s) and Open WebUI up to `AIOHTTP_CLIENT_TIMEOUT`; the feed shows `loading`.
- The feed says `error` for every started model: the gateway cannot reach llama-swap (`docker compose logs hearth-swap`).
- `models` says "weights download is not finished": the `<rev>.sha256` file is missing; run the archive script again.
- The gateway cannot write: `${HEARTH_DATA}/gateway` must belong to the user in `HEARTH_UID`; `hearth.sh up` creates it as the invoking user.

## Sources read

llama-swap v285: README (endpoint list), `docs/config.example.yaml` (apiKeys, capacities, evict_cost, routing capacity, cmdStop, ttl, unloadTimeout, metadata, `${env.X}` macros), `docs/kb/guides/model-runtime/ttl-and-unloading.md`, `routing/capacity-and-queues.md`, `connectivity/upstream-passthrough.md`, `operations/container-security.md`, `internal/server/api.go` (`handleListModels` sends `status.value` of `loaded` or `unloaded`; `handleRunning` returns `running[].state`) and `internal/server/server.go` (route list). vLLM-Omni v0.35.0rc1: `recipes/LTX/LTX-2.5.md`, `docs/serving/videos_api.md` (request fields, sync endpoint), `docs/user_guide/diffusion/cpu_offload.md`, `offloader/module_offload.md`, `docs/configuration/gpu_memory_utilization.md`, and the installed package (paths above). Capability fields: the READMEs of the image and video model folders on the NAS. OpenSpeakers: `configs/models.yaml`, its API routes and a relay note (read only). Not read in full: the FLUX.2 and Qwen-Image recipes, `layerwise_offload.md`, `image_generation_api.md`, `groups-and-matrix.md`; their numbers in the registry are the contract's starting values.
