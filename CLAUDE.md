# CLAUDE.md

This file provides guidance to Claude Code when working with code in this repository.

## Project Overview

Docker Compose stack for running Open WebUI with local AI models on a home server. Active services:

- **Open WebUI** — chat interface (port 8010)
- **vllm-gemma4-e4b** — Gemma4 4B, BF16, 128K context, text + vision + audio (port 8012, GPU 2)
- **Docling** — GPU-accelerated document/PDF extraction (port 5001, GPU 1)
- **Apache Tika** — document extraction fallback (port 8009)

Additional services are preserved as commented-out YAML blocks.

### Model layers (separate compose files, loaded with `scripts/stack.sh`)

| Layer | Service | Model | GPUs | Port |
|---|---|---|---|---|
| `docker-compose.glimmer.yaml` | `vllm-glimmer` | Meta Muse Glimmer 1.5, 30B dense BF16, text + image + video | 0 + 2 (tensor parallel 2) | 8013 |
| `docker-compose.inkling.yaml` | `vllm-inkling` | Thinking Machines Inkling 2 Mini, 26B MoE, text + image | 0 | 8014 |
| `docker-compose.webui-endpoints.yaml` | `open-webui` | one endpoint list covering Gemma, Glimmer and Inkling | n/a | n/a |

```bash
scripts/stack.sh glimmer up -d vllm-glimmer open-webui   # always name the services
scripts/stack.sh inkling up -d vllm-inkling open-webui
scripts/smoke_test.sh 8013 muse-glimmer [photo.jpg]       # models, chat, optional vision (SMOKE_TOOLS=1 adds a tool call)
```

- Always name the services on `up`: with no names compose also starts `vllm-gemma4-e4b`, which holds GPU 2.
- Glimmer needs GPU 0 + 2, so stop `vllm-gemma4-e4b` first. Inkling needs GPU 0 only, so it can run beside Gemma (GPU 2).
- Glimmer and Inkling use `restart: "no"` so a reboot never starts competing GPU services.
- Weights are read-only from `/mnt/nas/ai/models/{muse-glimmer-1.5,inkling-2-mini}/<variant>/<hf-commit>/` (cards and `<commit>.sha256` beside them). Nothing downloads at container start.
- Images: `vllm/vllm-openai:muse-glimmer-15-x86_64-cu130` (vLLM >= 0.36 nightly) and `vllm/vllm-openai:inkling-2-mini`. The Gemma image is too old (vLLM 0.19) for either.
- Glimmer parsers are `muse_glimmer` (underscore). Sampling: temp 1.0, top_p 0.95, top_k 64 via `--generation-config auto`; `reasoning_effort` low/medium/high/xhigh.
- Inkling on A6000 (Ampere SM86) is documented by vLLM but not in its verified-hardware list; tool calling is left off for Inkling until its parser flag is verified. Fallback: the ggml-org GGUFs on llama.cpp.
- GPU 0 and GPU 2 are on different CPU sockets with no NVLink, so Glimmer's tensor-parallel traffic crosses PCIe/QPI.

### Model archive (`scripts/archive_models.sh`)

`scripts/archive_models.sh models/<family>.manifest` downloads pinned Hugging Face revisions straight into the NAS model store (`/mnt/nas/ai/models/<family>/<variant>/<revision>/`). Nothing is staged on `/mnt/nvm`. Only missing or wrong-size files are fetched, so an interrupted run can simply be repeated. Every file is hashed and compared with the sha256 Hugging Face publishes, and the checksums go to `<revision>.sha256` beside the folder; a mismatch stops the run. `hf` leaves a small `.cache/` folder inside each revision folder (excluded from checksums). Manifests: `muse-glimmer-1.5`, `muse-glimmer-1.0` (archive only), `inkling-2-mini`. Add a model by adding a line. Downloads work without a token for these ungated repos.

## Commands

```bash
# Start all services
docker compose up -d

# Start specific service
docker compose up -d vllm-gemma4-e4b

# View logs
docker compose logs -f vllm-gemma4-e4b

# Stop services
docker compose down

# Health checks
curl http://localhost:8010        # Open WebUI
curl http://localhost:8012/health # vLLM
curl http://localhost:5001/health # Docling
curl http://localhost:8009        # Tika
```

## Architecture

### GPU Assignment

| GPU | Hardware | VRAM | Role |
|-----|----------|------|------|
| 0 | RTX A6000 | 48 GB | Reserved / testing; `vllm-inkling` or half of `vllm-glimmer` (layers) |
| 1 | RTX 3080 Ti | 12 GB | Docling |
| 2 | RTX A6000 | 48 GB | vllm-gemma4-e4b, or the other half of `vllm-glimmer` (layer) |

### Network and Volumes

- All services use the `oi_net` bridge network and communicate by container name
- Model cache and weights stored under `/mnt/nas/` — must exist before first `docker compose up`

### Port Mappings

| Port | Service |
|------|---------|
| 8010 | Open WebUI |
| 8012 | vLLM (active model) |
| 8013 | vllm-glimmer (layer) |
| 8014 | vllm-inkling (layer) |
| 5001 | Docling |
| 8009 | Apache Tika |

### Key Environment Variables (in `.env`)

- `HUGGING_TOKEN2` — HuggingFace read token; required for gated models (Gemma4)
- `WEBUI_SECRET_KEY` — Open WebUI session key

## Known Issues

### Gemma4 vision FP16 bug (vLLM issue #40290)

All Gemma4 sizes output only `<pad>` tokens for image inputs when `dtype=float16`. Root cause: BF16 overflow in SigLIP vision tower standardize step. Fix: `--dtype bfloat16`. The active `vllm-gemma4-e4b` service already includes this flag.

The commented-out `vllm-gemma4-31b` block is preserved for reference — do not use it without `--dtype bfloat16` if vision is needed.
