# Muse Glimmer 1.5 and Inkling 2 Mini on the A6000s: notes

Started 2026-12-20. Status: weights archived on the NAS, load tests in progress (results below are filled in as each test finishes; "not run" means exactly that).

Priority rule: OpenTranscribe work on this machine comes first. GPU tests are secondary and run niced, CPU-capped and under `scripts/gpu_yield_watchdog.sh`, which stops only our container if another process appears on its GPUs. If a test runs long, stop it, record the state here, and test later.

## What the models are

| | Muse Glimmer 1.5 (Meta) | Inkling 2 Mini (Thinking Machines Lab) |
|---|---|---|
| Size | 30B dense, 52 layers, 13 global-attention layers | 26.4B MoE, 3.4B active, middle layers looped 3x |
| Inputs | text, image, video, 1M+ context | text, image, 1M context |
| Licence | Apache-2.0 (plus a usage policy) | Apache-2.0 |
| Official precisions | BF16 59.6 GB, INT4 (QAT), NVFP4, GGUF Q4_K 17.4 GB + drafter | NVFP4 experts + FP8/BF16 rest, 20.2 GB (only one precision published) |
| Drafter (speculative decoding) | DFlash-2 `-assistant` repos | DSpark, built into the repo (mtp.safetensors) |
| vLLM image | `vllm/vllm-openai:muse-glimmer-15-x86_64-cu130` | `vllm/vllm-openai:inkling-2-mini` |

All figures are the publishers' own; none were reproduced here. The benchmark claims (Glimmer 1.5 ahead of Qwen and Inkling on most rows) come from Meta's table, and Meta's table has no Gemma model in it.

## Where everything is

- Weights: `/mnt/nas/ai/models/{muse-glimmer-1.5,muse-glimmer-1.0,inkling-2-mini}/<variant>/<hf-commit>/`, with `<hf-commit>.sha256` beside each. Every file was checked against the sha256 Hugging Face publishes.
- Code: this repo. `docker-compose.glimmer.yaml`, `docker-compose.inkling.yaml`, `docker-compose.webui-endpoints.yaml`, `scripts/stack.sh`, `scripts/archive_models.sh`, `scripts/smoke_test.sh`, `scripts/gpu_yield_watchdog.sh`, `models/*.manifest`.

## Test plan and results

| # | Test | GPUs | Result |
|---|---|---|---|
| 1 | Inkling official in vLLM | 1 | not run (image still pulling) |
| 2 | Glimmer FP8 community build in vLLM (Ampere-native format) | 1 | not run (download and vetting pending) |
| 3 | Glimmer INT4 GGUF (Meta) in llama.cpp | 1 | not run |
| 4 | Glimmer NVFP4 in vLLM (expected to fail on Ampere) | 1 | not run |
| 5 | Glimmer BF16 in vLLM, tensor parallel 2 | 0 + 2 | in progress |

## Lessons so far

- Pasted summaries of these models were partly wrong or unverified (a `muse` parser name where the docs say `muse_glimmer`; a vLLM flag set copied from another model). Read the publisher's recipe and card, not a summary.
- The old Gemma vLLM image (0.19) cannot load either model. Use the model-specific images above.
- Docker's storage root here is on the NAS (`/mnt/nas/docker`). The first container create from a 25 GB image took about seven minutes. If the client is killed during a create, the daemon keeps creating and holds the container name, so a retry fails with "name already in use". Wait for the daemon instead of retrying.
- The NAS is the shared bottleneck: image extraction, weight downloads, checksums and container creation all slow each other down. Do not overlap them.
- Staging downloads on `/mnt/nvm` pushed it to 85%. The archive script now writes straight to the NAS and verifies against Hugging Face hashes, so nothing is staged locally.
- Unauthenticated model APIs bind to `127.0.0.1` only; Open WebUI reaches them over the Docker network.
- A third-party quant (the FP8 build) is vetted as data first: Hugging Face scan, no custom-code hooks, text files diffed against Meta's, script read but never run. Tensor-level checks follow the download.
- An over-greedy scripted edit deleted part of `CLAUDE.md`. It was restored from git; edit one paragraph at a time with exact matches.
