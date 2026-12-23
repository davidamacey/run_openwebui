# CLAUDE.md

This file provides guidance to Claude Code when working with code in this repository.

## Project Overview

Docker Compose stack for running Open WebUI with local AI models on a home server. Active services:

- **Open WebUI** — chat interface (port 8010)
- **Docling** — GPU-accelerated document/PDF extraction (port 5001, GPU 0, shares the card with Glimmer)
- **Apache Tika** — document extraction fallback (port 8009)

The household setup (Hearth) is described in [`docs/HEARTH.md`](docs/HEARTH.md). Open work after the 0.1.0 release (the sign-in gate, the other apps, the owner's steps) is in [`docs/design/handoff_2026-12-23.md`](docs/design/handoff_2026-12-23.md); read it first. Gemma4 E4B (port 8012) is the optional overlay `compose/gemma4-e4b.yaml`. Additional services are preserved as commented-out YAML blocks.

### Model layers (separate compose files, loaded with `scripts/stack.sh`)

Pick the layer by what fits the GPUs. Results, speeds and limits are in [`docs/glimmer_inkling_notes.md`](docs/glimmer_inkling_notes.md).

| Layer | Service | Model / format | GPUs | Port | Status on the A6000s |
|---|---|---|---|---|---|
| `glimmer` | `vllm-glimmer` | Glimmer 1.5 BF16 (Meta, 60 GB), vLLM, DFlash drafter | 0 + 2 (TP 2) | 8013 | works |
| `glimmer` + `glimmer-tput` | `vllm-glimmer` | same weights, no drafter, more requests in flight | 0 + 2 | 8013 | throughput profile for batch work |
| `glimmer-gptq` (+ `glimmer-gptq-draft`) | `vllm-glimmer-gptq` | Glimmer 1.5 community GPTQ INT4 W4A16 (21 GB), vLLM, one card, optional Meta drafter | 0 | 8018 | best single card: 121 tok/s and 6-8.6 crops/s with the drafter; vetted, see notes |
| `glimmer-fp8` | `vllm-glimmer-fp8` | Glimmer 1.5 community FP8 (34 GB), vLLM, one card | 0 | 8017 | vetted, see notes |
| `gguf` | `llama-glimmer` | Glimmer 1.5 INT4 GGUF (Meta, 17 GB), llama.cpp, DFlash drafter | 0 | 8015 | works |
| `gguf` | `llama-inkling` | Inkling 2 Mini IQ4_NL GGUF (ggml-org, 17.6 GB), llama.cpp | 0 | 8016 | works |
| `inkling` | `vllm-inkling` | Inkling 2 Mini official weights, vLLM | 0 | 8014 | does NOT start on Ampere (needs compute capability 9.0+); for Hopper/Blackwell hosts |
| `webui-endpoints` | `open-webui` | one endpoint list for every service above and Gemma | n/a | n/a | n/a |

```bash
scripts/stack.sh glimmer up -d vllm-glimmer open-webui                  # always name the services
scripts/stack.sh glimmer+glimmer-tput up -d vllm-glimmer open-webui     # stacked layers: later ones override
scripts/stack.sh gguf up -d llama-glimmer open-webui
scripts/stack.sh glimmer-gptq+glimmer-gptq-draft up -d vllm-glimmer-gptq open-webui   # one card, vLLM, fastest measured
scripts/smoke_test.sh 8015 muse-glimmer-gguf [photo.jpg]                # models, chat, optional vision
scripts/test_model.sh gguf llama-glimmer 8015 muse-glimmer-gguf 0       # full cycle: start, test, save results, tear down
scripts/run_model_matrix.sh                                              # every setup, one at a time, idle priority
```

- Always name the services on `up`: with no names compose also starts `vllm-gemma4-e4b`, which holds GPU 2.
- `glimmer` needs GPU 0 + 2, so stop `vllm-gemma4-e4b` first. One-card layers use GPU 0 and can run beside Gemma (GPU 2). Two model layers cannot share GPU 0.
- Every model layer uses `restart: "no"` (a reboot never starts competing GPU services) and `127.0.0.1` port binding (the APIs have no authentication; Open WebUI reaches them over `oi_net`).
- Weights are read-only from `/mnt/nas/ai/models/{muse-glimmer-1.5,inkling-2-mini}/<variant>/<hf-commit>/` (cards and `<commit>.sha256` beside them). Nothing downloads at container start. Only revisions pinned in the compose files are used.
- **vLLM compile cache** lives on the NAS, not in the container: `/mnt/nas/ai/cache/vllm_compile_cache/<layer>/{vllm,triton}` mounted at `/root/.cache/vllm` and `/root/.triton`. A restart with a warm cache skips torch.compile (first start about 8 min, later ones shorter). Do not put caches in the models folder.
- **Logs**: json-file rotation 50 MB x 3 per container. `scripts/test_model.sh` saves the full container log and, on failure, the failing step, exit code and OOM flag, to `docs/test_results/`.
- Images: `vllm/vllm-openai:muse-glimmer-15-x86_64-cu130` (vLLM >= 0.36 nightly), `vllm/vllm-openai:inkling-2-mini`, `ghcr.io/ggml-org/llama.cpp:server-cuda`. The Gemma image is too old (vLLM 0.19) for either model.
- Glimmer parsers are `muse_glimmer` (underscore). Sampling: temp 1.0, top_p 0.95, top_k 64 via `--generation-config auto` (never greedy); `reasoning_effort` low/medium/high/xhigh.
- vLLM needs enough KV-cache memory after weights, drafter, video cache and CUDA graphs: Glimmer BF16 on 2 x 48 GB needs `--gpu-memory-utilization 0.94` at 65536 context (0.90 at 131072 failed with "No available memory for the cache blocks").
- GPU 0 and GPU 2 are on different CPU sockets with no NVLink, so tensor-parallel traffic crosses PCIe/QPI.
- GPUs are shared with other projects (OpenTranscribe has priority). `scripts/gpu_yield_watchdog.sh` stops our container if another process appears on its GPUs; `scripts/run_model_matrix.sh` waits for empty GPUs and halts on `.claude/tmp/STOP` or unread relay mail.
- Third-party quants are vetted before use: `scripts/compare_quant_weights.py` (tensor names, shapes, byte-identity of unquantized tensors) and `scripts/check_fp8_dequant.py` (dequantization error), then a behavioural comparison against the official weights.

### Model archive (`scripts/archive_models.sh`)

Manifests also list the community builds (`fp8-community`, `gptq-community`), each vetted before use (notes sections 4 and 4.1). `scripts/archive_models.sh models/<family>.manifest` downloads pinned Hugging Face revisions straight into the NAS model store (`/mnt/nas/ai/models/<family>/<variant>/<revision>/`). Nothing is staged on `/mnt/nvm`. Only missing or wrong-size files are fetched, so an interrupted run can simply be repeated. Every file is hashed and compared with the sha256 Hugging Face publishes, and the checksums go to `<revision>.sha256` beside the folder; a mismatch stops the run. `hf` leaves a small `.cache/` folder inside each revision folder (excluded from checksums). Manifests: `muse-glimmer-1.5`, `muse-glimmer-1.0` (archive only), `inkling-2-mini`. Add a model by adding a line. Downloads work without a token for these ungated repos.

## Commands

```bash
# Start all services
docker compose up -d

# Start the optional Gemma overlay
docker compose -f docker-compose.yaml -f compose/gemma4-e4b.yaml up -d vllm-gemma4-e4b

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
| 0 | RTX A6000 | 48 GB | Docling and Glimmer (Hearth); any one-card model layer (`glimmer-fp8`, `gguf`), or half of `vllm-glimmer` |
| 1 | RTX 3080 Ti | 12 GB | free (planned: speech models) |
| 2 | RTX A6000 | 48 GB | optional vllm-gemma4-e4b overlay, or the other half of `vllm-glimmer` (layer) |

### Network and Volumes

- All services use the `oi_net` bridge network and communicate by container name
- Model cache and weights stored under `/mnt/nas/` — must exist before first `docker compose up`

### Port Mappings

| Port | Service |
|------|---------|
| 8010 | Open WebUI |
| 8012 | vLLM (active model) |
| 8013 | vllm-glimmer (layer) |
| 8014 | vllm-inkling (layer; not runnable on Ampere) |
| 8015 | llama-glimmer (gguf layer) |
| 8016 | llama-inkling (gguf layer) |
| 8017 | vllm-glimmer-fp8 (layer) |
| 8018 | vllm-glimmer-gptq (layer) |
| 5001 | Docling |
| 8009 | Apache Tika |

### Key Environment Variables (in `.env`)

- `HUGGING_TOKEN` — HuggingFace read token; required for gated models (Gemma4)
- `WEBUI_SECRET_KEY` — Open WebUI session key

## Known Issues

### Gemma4 vision FP16 bug (vLLM issue #40290)

All Gemma4 sizes output only `<pad>` tokens for image inputs when `dtype=float16`. Root cause: BF16 overflow in SigLIP vision tower standardize step. Fix: `--dtype bfloat16`. The active `vllm-gemma4-e4b` service already includes this flag.

The commented-out `vllm-gemma4-31b` block is preserved for reference — do not use it without `--dtype bfloat16` if vision is needed.
