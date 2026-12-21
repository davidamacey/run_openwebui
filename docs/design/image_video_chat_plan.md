# Plan: one Open WebUI for chat, coding, images and video, all local

Status: research done 2026-12-20, nothing built yet. GPU 0 is busy with the coding-agent bake-off, GPUs 1 and 2 belong to OpenTranscribe, so
the image and video tests wait for a free GPU window. Every step below is meant to be a command in this repo, and the docs get a section per capability.

## Name and scope: **Hearth**, the home-lab AI studio

Hearth is the whole thing: one central Open WebUI that everyone on the home network can use to chat, code, make images and make videos, all on our own GPUs. Parts:

| Part | What it is |
|---|---|
| Hearth Chat | Open WebUI (pinned v0.14.3) with Glimmer 1.5 INT4 on vLLM as the default chat, vision and coding model |
| Hearth Images | vLLM-Omni serving FLUX.3 Image Klein (default), FLUX.2-klein-4B (small, shares a card), plus Qwen-Image-2512, FLUX.2-klein-9B and FLUX.2-dev for quality comparisons (the FLUX.2 models are non-commercial: fine at home) |
| Hearth Video | vLLM-Omni serving LTX-2.5 (distilled one-stage first), started on demand |
| Hearth Gallery | our own page: every image and video made, with prompt, model, settings, time, who made it and the chat it came from; filters; "make this again with another model" |
| Hearth Switchboard | start and stop the model servers from a page or from chat ("turn on video"), so GPUs are shared sensibly |

Acceptance (the "family test"): a non-technical family member on a phone or laptop signs in, types "a watercolour of our dog on a beach" or "a 5 second video of waves", and gets the result in chat within a sensible time with no settings; the gallery shows it; nothing needs ComfyUI, a terminal, or an admin.

Findings that shape the design (read from Open WebUI v0.14.3 source, `/mnt/nvm/repos/open-webui`, and the vLLM-Omni docs, 2026-12-20):
- Open WebUI's video connection calls `POST <url>/videos` (multipart: `model`, `prompt`, `seconds`, `size`, `input_reference`), polls `GET <url>/videos/{id}` until `status` is `completed`, `succeeded` or `failed`, then downloads `<url>/videos/{id}/content`. vLLM-Omni serves exactly these routes under `/v1/videos` with `queued`, `in_progress`, `completed`. They should connect with no code change; to be tested.
- Images: Open WebUI posts to `<url>/images/generations`; vLLM-Omni serves it (base64 JSON).
- Open WebUI has no gallery of generated media (the one old issue, #2935, was about a proxy problem). So the gallery is new work: first as a separate small app that reads Open WebUI's data through its API; only if that cannot show the chat metadata do we patch our clone of Open WebUI, and a patch that works here can later be offered upstream as a PR (decision after it works).
- Home use: the FLUX.2 weights are non-commercial, the FLUX.3 klein and LTX-2.x licences allow home use; nothing from this stack is published or sold.

## The gallery as an Open WebUI feature (our clone, their patterns)

Clone: `/mnt/nvm/repos/open-webui`, branch `feat/media-gallery`, started from the release we run (v0.14.3). It is built and run from source in our compose (`hearth-webui` image), so it works here first.
How Open WebUI already stores generated media (v0.14.3): `routers/images.py upload_image()` saves each image or video through the normal file upload (`File` table: `meta` JSON, `path`, `created_at`) and links it to the chat message with `Chats.insert_chat_files`. So the data exists; what is missing is a place to browse it and the generation details (prompt, model, size, seconds) in `meta`.
Planned change, following the existing layout: backend `routers/` gets a small media listing endpoint (the user's own generated images and videos, filters for kind, model, date, text; paging like the other list endpoints); the generation code adds prompt, model, size and duration to the file `meta`; the frontend gets a **Library > Media** tab next to Notes, Artifacts and Canvases (`src/routes/(app)/library`, `src/lib/components/library`, `src/lib/apis`), with a grid, a detail view (prompt, settings, the chat it came from, "make it again with another model") and the existing i18n strings pattern.

Contributing upstream (their rules, from `.github/pull_request_template.md` in the clone): no code PR unless a maintainer asked for it; the way in is an Issue or a Discussion proposal first; PRs target `dev`, one logical unit, `feat:` title prefix, UI changes need screenshots or a recording, no new tests unless a maintainer asks; the Contributor License Agreement grants Open WebUI Inc. a perpetual licence to the contribution, and the project licence keeps its branding rule. So: build and test it here, fork `open-webui/open-webui` into the owner's GitHub account when ready (not before), rebase the branch onto `dev`, post a Discussion with screenshots, and open the PR only if a maintainer asks.

## Choosing and loading models from the UI (Hearth Switchboard)

Wanted: a dropdown to pick the image model (FLUX.3 klein, FLUX.2 klein 4B/9B, FLUX.2 dev, Qwen-Image) and the video model, a visible "loading model, then generating" state, models loaded onto a GPU only when used and unloaded after a while, and one or two GPUs.
- **Dropdown:** Open WebUI already lets a user pick the image model per chat from the connection's model list (the "+" menu next to Image) and has a default image and default video model in admin settings. If the connection's `/v1/models` lists every downloaded model, the dropdown shows them. No UI patch is needed for the choice itself.
- **Loading on demand:** use **llama-swap** (`mostlygeek/llama-swap`, MIT, one Go binary, active: release v285 on 2026-12-20) instead of writing our own: it proxies `v1/chat/completions`, `v1/images/generations`, `v1/images/edits`, lists models at `v1/models`, starts a model server on the first request (`cmd`, Docker supported via `cmd`/`cmdStop`), unloads after a `ttl`, has groups so Glimmer can stay loaded while image models swap, `/running`, `POST /api/models/unload/:id`, a web UI with load/unload, and request metrics. It does **not** list `v1/videos`, which Open WebUI's video connection needs (`POST /videos`, `GET /videos/{id}`, `GET /videos/{id}/content`): the video path gets a thin wrapper that starts the LTX container on the first request and forwards to vLLM-Omni (or we add the route to llama-swap and offer it upstream). To confirm by test.
- **The "loading" state:** a request for a cold model simply waits (a vLLM-Omni model load is minutes for the video model, tens of seconds for FLUX). Open WebUI shows its generating indicator meanwhile. A clearer "Loading FLUX.3 klein onto GPU 0..." message needs a small Open WebUI change that reads llama-swap's `/running` status; this goes in the same fork as the gallery.
- **Buttons and chat commands:** the switchboard page is llama-swap's own UI plus, if wanted, one small Hearth page with "Video: on/off"; a chat tool ("turn on video") calls llama-swap's unload/load API.
- **One or two GPUs:** each model entry in the llama-swap config names its GPU (`CUDA_VISIBLE_DEVICES`) and its memory fraction. GPU 0 holds Glimmer (and a small image model if the memory fits); the second A6000 is used for video and big image models **only when OpenTranscribe releases it**: GPU 2 is theirs today, so everything is tested on GPU 0 first.

## Restoration and upscaling (research, parked)

LTX's x2 latent upscaler is part of its two-stage generator (half size first, upscale the latent, 3 refine steps), so it fits AI-generated video. Old TV material has no such latent: it needs decoded frames and a pixel-space restoration model (SeedVR2 has a vLLM-Omni recipe; Real-ESRGAN from the video-upscaler project) or LTX's video-to-video restoration add-ons (Restore, Deblur, Decompression, Refine-Details: names only, not read or tested). The same serving and gallery path would carry it: a "restore" job takes a video in and returns one out. Revisit after the chat, image and video paths work.

## Work split for agents (lanes, own worktrees, one test wave at the end)

| Lane | Job | Needs |
|---|---|---|
| A. Platform | Open WebUI v0.14.3 built from our clone, central LAN setup with accounts, Glimmer as the default model, compose layers and README | GPU 0 |
| B. Serving | vLLM-Omni layers for the image and video models, llama-swap config and the video wrapper, measured memory and timings, co-hosting test (Glimmer with a small image model) | GPU 0, downloads |
| C. Gallery and status | Library > Media tab, generation metadata in file `meta`, the "loading model" message (branch `feat/media-gallery` in the clone) | A running |
| D. Tool calling | the chat model's image and video tools and the "turn video on" tool, prompt presets so the chat model picks size and length | A and B |

A runs first; B and C can run in parallel after A; D after B. Each lane uses `.claude/worktrees/<name>` in its repo.

## Goal

From a fresh machine with Docker and an NVIDIA GPU: `scripts/stack.sh <layers> up -d ...` gives Open WebUI with
1. **chat and coding help** from one model (Glimmer 1.5 INT4 on vLLM; it already serves chat, vision and tool calls),
2. **image generation and editing** from the best open image model that fits, started as its own container,
3. **video generation** from LTX, started as its own container,
and the README / `docs/MODEL_GUIDE.md` explain each of the three setups plus the offline coding agent. No ComfyUI or AUTOMATIC1111 *interface* is needed by users.

## Principle: prompt in, finished result out (owner decision 2026-12-20)

Nobody should have to open a node editor or tune sliders. The owner types a request in chat and gets the image or video; the settings are decided for them.
How, in order of preference:
1. **Distilled models with fixed presets.** Use the distilled FLUX.3 Image Klein and the distilled LTX-2.5: few steps and fixed guidance are part of the model, so the only real choices left are aspect ratio, length and seed.
   The presets live in the Open WebUI connection (Image Size, Steps, Additional Parameters; Video Size, Video Length, Additional Parameters) and in the compose layer, written down in the docs. If a ComfyUI workflow is needed it is a one-time file in this repo, never opened by a user.
2. **The chat model chooses.** Glimmer writes the detailed prompt (Open WebUI's native `generate_image` / video tools, or Legacy mode's prompt-rewrite step) and can ask for several images or pass a source image. A short system prompt in the chat-model preset tells it the house style, default aspect ratios and clip lengths. Which arguments the built-in tools accept (size, count, length) is **unverified** and is checked in step 5.
3. **A small custom "Studio" page, only if Open WebUI is not enough.** One prompt box, three optional toggles (aspect, length, quality), progress, a gallery of past results. It would be SvelteKit + FastAPI like our other apps and would call the same image and video servers, so nothing is lost by starting with Open WebUI alone.
   It is also a good job for the local coding agent bake-off winner.

## Findings (sources in the final answer of 2026-12-20; check the licence files before relying on any of them)

**Open WebUI** (latest release v0.14.3, 2026-12-18; our compose follows `main`, so pin it):
- Images: admin Settings > Images & Videos > "Manage Image Connections". Connection types: OpenAI compatible (any server with an OpenAI-style
  images API: `POST <URL>/images/generations`, edits `POST <URL>/images/edits`), Gemini, ComfyUI (own workflows), AUTOMATIC1111 (no edits).
  Users switch "Image" on in the chat "+" menu. In the default Native mode the chat model calls a `generate_image` tool, so the chat model
  must call tools reliably (Glimmer does). Legacy mode sends every message to the image model.
- Video: built in (off by default, `ENABLE_VIDEO_GENERATION`): Settings > Images & Videos > Videos > "Manage Video Connections"; per model switch Video Generation on
  (Workspace > Models > Edit) and keep the built-in tool category on; users switch "Video" on in the "+" menu. Connection types: OpenAI-compatible, OpenRouter, **ComfyUI with a user-supplied
  API-format workflow** (Wan, LTX-Video, HunyuanVideo named). It waits up to 15 minutes, polling every 5 s (`VIDEO_GENERATION_TIMEOUT`, `VIDEO_GENERATION_POLL_INTERVAL`).
  The docs do not give the request/response schema for the OpenAI-compatible video type: it must be read from the Open WebUI source or tested.

**Image models**
- FLUX.3 Image Klein (Black Forest Labs, 2026-10-15): 5.6B parameters, 11.2 GB in BF16, text-to-image, editing, multi-reference, 4K; gated on Hugging Face,
  FLUX Kommunity licence (free under US$5M revenue). `black-forest-labs/flux-3-image-klein` (distilled), `-base`, and a ComfyUI-packaged variant.
- FLUX.2 [dev] (32B, 2025-11): highest quality in reviews, non-commercial licence, needs fp8 or offload on one 48 GB card. FLUX.2 klein 4B/9B (2026-01) are smaller.
- Qwen-Image-2512 (20B, Apache-2.0) is the usual pick for commercial use and readable text in images; HunyuanImage 3.0 (80B MoE) needs several GPUs and has regional licence limits.
- Not established: which of these wins on our own prompts. A small side-by-side (same 12 prompts, one A6000) is part of the plan.

**Video models**
- LTX-2.5 (Lightricks, 22B, audio and video, 2026-07/08): official `Lightricks/LTX-2.5` (gated, LTX-2.x community licence with a revenue threshold), a `-Diffusers` repo, many IC-LoRAs.
  Files: dev and distilled transformers (42 GB BF16, 21.5 GB INT8, 18.7 GB NVFP4 distilled), text encoder Gemma 4 12B (26 GB BF16, 15.4 GB INT8), spatial upscaler, VAE.
  Official minimum is a 32 GB GPU; INT8 transformer + INT8 text encoder is about 37 GB, so it fits one A6000 with little spare room. NVFP4 needs Blackwell.
- Alternatives named for Open WebUI: Wan, HunyuanVideo (via ComfyUI).

**Serving**
- vLLM-Omni (vllm-project): serves image generation at `/v1/images/generations` (FLUX.2-klein 4B/9B and FLUX.2-dev listed; FLUX.2-dev needs CPU offload on one 80 GB GPU in its docs) and has a video route (`/v1/videos/sync` seen in an AWS write-up). Support for FLUX.3 and LTX-2.5 is **unverified**.
- ComfyUI can run headless (API only, no one opens its page) and is the documented Open WebUI route for video; LTX-2.5 and FLUX.3 klein ship ComfyUI-packaged weights.

## Architecture

```
Open WebUI (pinned v0.14.3) --chat/tools--> vLLM Glimmer INT4 (GPU 0, port 8018)
        |--images (OpenAI-compatible connection)--> image server  (own container, own GPU window)
        |--video (ComfyUI or OpenAI-compatible connection)--> video server (own container)
```

Layers, in the existing style: `docker-compose.image.yaml`, `docker-compose.video.yaml`, `webui-endpoints` extended with the image and video connection settings, all via `scripts/stack.sh`.
GPU budget on one 48 GB card: Glimmer INT4 with the drafter (21 GB + cache) and an image or video model cannot stay loaded together unless the context is cut,
so the stack either (a) uses two cards, (b) starts the image/video server on demand and stops it afterwards, or (c) runs Glimmer at a smaller `--gpu-memory-utilization`. Decide by measuring in step 4.

## Steps

0. **Pin and update Open WebUI** to v0.14.3 in `docker-compose.yaml` (tag from env, default the pinned version); replace the old `IMAGE_GENERATION_ENGINE=comfyui` env lines with the connection-based settings. Test: container healthy, chat with Glimmer works.
1. **Chatbot with Glimmer** as the default chat and coding model: `webui-endpoints` points at port 8018; document the three commands; check native function calling works from the UI.
2. **Image server, first candidate: vLLM-Omni** (official vLLM project). Check the image tag, the list of supported models, the `/v1/images/generations` response shape. Test models in this order: FLUX.2 klein 4B (smoke test, small), FLUX.3 Image Klein (needs the Hugging Face licence accepted by the owner), Qwen-Image-2512, FLUX.2 [dev] fp8.
   If vLLM-Omni lacks a model, fall back to ComfyUI headless with a workflow JSON in `opencode`-style `workflows/` (stored in this repo) and Open WebUI's ComfyUI connection.
3. **Image comparison**: same prompts (portraits, text on signs, product shot, scene with 3 objects, edit task) on each model; time per image, VRAM, quality notes, saved images in `docs/test_results/images/`.
4. **Video server**: LTX-2.5 INT8 (transformer + text encoder) on one A6000. First check whether vLLM-Omni serves it; otherwise ComfyUI headless with the LTX-2.5 workflow, connected through Open WebUI's ComfyUI video connection. Measure: seconds per clip (5 s at 720p and 1080p), VRAM, with and without the Gemma 4 12B text encoder shared with our existing copy.
5. **Wire it all in Open WebUI**: connections as environment variables or a one-time admin step documented with screenshots; test "Image" and "Video" from the + menu with Glimmer as the chat model.
6. **Docs**: README section per capability (chatbot, coding agent, images, video), `MODEL_GUIDE.md` gets image generation and video generation sections with measured results, CHANGELOG entry.

## Needs from the owner

- Accept the Hugging Face licences for `black-forest-labs/flux-3-image-klein` and `Lightricks/LTX-2.5` (gated; the existing token in `.env` is used by the download script, never printed).
- A GPU window: after the bake-off queue finishes, or a card OpenTranscribe releases.
- Decide the licence stance: FLUX.3 klein (Kommunity, free under US$5M) and LTX-2.x (revenue threshold) are fine for home use; not Apache.

## Verification

Each step ends with a real check, not a 200: an image generated through the Open WebUI chat opened and described, a video clip played (frames extracted and checked), timings recorded in `docs/test_results/`.
