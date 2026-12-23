# Local AI at home: Open WebUI chat and local coding agents

[![ci](https://github.com/davidamacey/run_openwebui/actions/workflows/ci.yml/badge.svg)](https://github.com/davidamacey/run_openwebui/actions/workflows/ci.yml)
[![docs](https://github.com/davidamacey/run_openwebui/actions/workflows/docs.yml/badge.svg)](https://davidamacey.github.io/run_openwebui/)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL%20v3-blue.svg)](LICENSE)

Run AI models on your own server. The model layers run **100% locally**: no API keys, no cloud costs. The Hearth household setup below chats through the Anthropic API by default, with the local model as an option. This repo does two things:

| | What | Start here |
|---|---|---|
| **1. A household chatbot** | Open WebUI in front of Claude or a local vLLM model, with GPU document extraction (Docling, Tika), vision and audio | [Quick Start](#quick-start) below |
| **2. Local coding agents** | Which open models are good enough to code offline on one 48 GB GPU, how to serve them, and a head-to-head test where each model builds the same web app unattended | [Local coding agents](#local-coding-agents-and-the-models-for-them) below |

Everything runs in Docker Compose. Tested on one RTX A6000 (48 GB) per model with other GPUs for helpers; the numbers in the docs are from that hardware.

**Hearth**, the household setup built on the chat stack (accounts, images, video, speech, chat tools,
our Open WebUI changes), has its own documentation site: <https://davidamacey.github.io/run_openwebui/>
(source in [`docs-site/`](docs-site/README.md)).

## Repository layout

| Path | Contents |
|---|---|
| `docker-compose.yaml` | the chat stack: Open WebUI (Hearth build), Docling, Tika; Glimmer and the Hearth settings come from `compose/glimmer-gptq.yaml` and `compose/hearth.yaml`, Gemma 4 E4B is the optional `compose/gemma4-e4b.yaml` |
| `compose/<layer>.yaml` | one model per layer (Glimmer, Gemma 4, Qwen3.8, Qwen4, GGUF/llama.cpp, Inkling, Ollama); run with `scripts/stack.sh <layer> up -d <service>` |
| `scripts/` | stack helper, smoke tests, model archive and test matrix, agent runner, bake-off queue, report and walkthrough tools |
| `models/` | manifests for downloading pinned model revisions into a model store |
| `opencode/` | OpenCode config template and helper tools for the local coding agent |
| `docs/` | guides and results, indexed in [`docs/README.md`](docs/README.md) |

## What You Get

- **Open WebUI** — chat interface with conversation history and model switching; Hearth adds accounts, images, video, speech and a gallery
- **Chat model**: Hearth uses Claude Haiku 5.5 (needs an Anthropic API key); the local Muse Glimmer 1.5, a community INT4 build served by vLLM on one 48 GB GPU, is optional (`HEARTH_LOCAL_CHAT=1`) and is what the quick start below runs
- **Docling** — GPU-accelerated document/PDF extraction, primary extraction engine
- **Apache Tika** — lightweight CPU document extraction, fallback
- **Where data goes**: with the local model everything stays on your server; with Claude, chats are sent to Anthropic

Gemma 4 E4B (text, vision, audio) and the other models are optional layers in `compose/`.

## Hardware Requirements

### Reference Setup

| GPU | Model | VRAM | Role |
|-----|-------|------|------|
| GPU 0 | RTX A6000 | 48 GB | Glimmer and Docling |
| GPU 1 | RTX 3080 Ti | 12 GB | free |
| GPU 2 | RTX A6000 | 48 GB | free, or the optional Gemma 4 overlay, or the other half of two-card Glimmer |

You need Linux, Docker with Compose v2 and the NVIDIA Container Toolkit, and 32 GB of system RAM or more. What each model needs, and how fast it is, is in [`docs/MODEL_GUIDE.md`](docs/MODEL_GUIDE.md).

---

## Quick Start

For the full household setup, follow the [Hearth install guide](https://davidamacey.github.io/run_openwebui/docs/getting-started/install). Its Open WebUI image is built from our branch, which is **not published yet**. A plain chat with the stock Open WebUI image (without the gallery and panels):

1. **Clone the repository**
   ```bash
   git clone https://github.com/davidamacey/run_openwebui.git
   cd run_openwebui
   ```

2. **Create your `.env` file** (never commit it)
   ```bash
   cp .env.example .env
   ```
   Set `WEBUI_SECRET_KEY` to a long random string (`openssl rand -hex 32`), and add:
   ```bash
   HEARTH_WEBUI_IMAGE=ghcr.io/open-webui/open-webui:v0.14.3
   HEARTH_DATA=<a folder for Open WebUI's data>
   ```

3. **Download the chat model.** The compose files read weights from `/mnt/nas/ai/models`; change the volume paths in `compose/glimmer-gptq.yaml` if yours differ. The manifest lists every build; keep only its `gptq-community` line in a copy to fetch just the one used here.
   ```bash
   scripts/archive_models.sh models/muse-glimmer-1.5.manifest
   ```

4. **Pull the Open WebUI image** (compose is set never to pull it) and **start**. Check the GPU numbers in the compose files first.
   ```bash
   docker pull ghcr.io/open-webui/open-webui:v0.14.3
   scripts/stack.sh glimmer-gptq up -d vllm-glimmer-gptq open-webui
   ```
   The first start takes several minutes while vLLM compiles: `docker compose logs -f vllm-glimmer-gptq`.

5. **Open** `http://localhost:8010` and create the first account, which is the administrator.

---

## Services

| Service | Port | Description |
|---------|------|-------------|
| Open WebUI | 8010 | Chat interface |
| Glimmer (`compose/glimmer-gptq.yaml`) | 8018 | Chat model, GPU 0 |
| Docling | 5001 | GPU-accelerated document extraction (primary), GPU 0 |
| Apache Tika | 8009 | CPU document extraction (fallback) |
| Gemma 4 E4B (`compose/gemma4-e4b.yaml`, optional) | 8012 | Text, vision and audio, GPU 2 |

The older model services that are commented out in `docker-compose.yaml` are kept for reference only; use the layers instead.

---

## Switching Models

Each model is its own compose layer in `compose/`, started with `scripts/stack.sh <layer> up -d <service> open-webui`. Always name the services. Two models cannot share a GPU, so stop one before you start another on the same card. The layers, their GPUs and ports are in [`docs/MODEL_GUIDE.md`](docs/MODEL_GUIDE.md).

> **Important**: Gemma 4 models require the `vllm/vllm-openai:gemma4-cu130` image, not `latest`.

---

## vLLM Configuration Reference

Each vLLM service passes flags to the `vllm serve` command. The values below are those of the optional Gemma 4 E4B overlay:

### Memory and context

| Flag | Default in this repo | What it does |
|------|---------------------|--------------|
| `--max-model-len` | 131072 (E4B) | Maximum sequence length (prompt + output). Reduce if you get OOM on first load. |
| `--gpu-memory-utilization` | 0.90 | Fraction of GPU VRAM allocated to vLLM. Reduce to leave room for other processes. |
| `--max-num-seqs` | 8 (E4B) | Maximum concurrent requests. Reduce to lower memory usage at the cost of throughput. |
| `--swap-space` | not set (E4B) | CPU RAM (GB) used to offload KV cache blocks when GPU is full. Set to 32 if you want longer queues. |

### Reasoning and tool use

| Flag | What it does |
|------|--------------|
| `--reasoning-parser gemma4` | Enables structured reasoning output (thinking tokens). Gemma4 uses `<start_of_turn>thinking` blocks. |
| `--enable-auto-tool-choice` | Allows the model to call tools defined in the system prompt automatically. |
| `--tool-call-parser gemma4` | Parses Gemma4's tool call format from the output stream. |

These three flags together enable Open WebUI's tool/function calling features (web search, code execution, etc.). Remove them if you only need plain chat and want to reduce overhead.

### Multimodal

| Flag | What it does |
|------|--------------|
| `--limit-mm-per-prompt '{"image":4,"audio":1}'` | Maximum images and audio clips per request. E4B supports both; 31B supports images only. |
| `--chat-template /vllm-workspace/examples/tool_chat_template_gemma4.jinja` | Gemma4-specific chat template that correctly inserts `<\|image\|>` and `<\|audio\|>` tokens. Required for multimodal input. |
| `--dtype bfloat16` | Loads model weights in BF16. **Required for Gemma4** — see Known Issues. |

### Performance

| Flag | What it does |
|------|--------------|
| `--async-scheduling` | Enables async request scheduling for better throughput under concurrent load. |
| `VLLM_ATTENTION_BACKEND: TRITON_ATTN_VLLM_V1` | Forces the Triton attention kernel. Required for Gemma4 due to its heterogeneous head dimensions (head_dim=256 / global_head_dim=512). |

---

## Document Extraction: Docling vs Tika

Both services run simultaneously. Open WebUI uses Docling as the primary engine; Tika is available as a fallback.

| | Docling | Apache Tika |
|-|---------|-------------|
| **Best for** | Complex PDFs, scanned documents, tables, multi-column layouts, diagrams | Plain text extraction, Office files, simple PDFs |
| **Processing** | GPU-accelerated (ONNX vision models) | CPU only |
| **Accuracy** | High — layout-aware, preserves structure | Lower on complex layouts |
| **Speed** | Slower on first request (model warm-up) | Fast for simple documents |
| **Models** | Bundled in the Docker image (no separate download) | None — rule-based extraction |
| **Port** | 5001 | 8009 |

### Configuring in Open WebUI

After first start, go to **Admin Panel → Settings → Documents** and confirm:
- Content Extraction Engine: **Docling**
- Docling Server URL: `http://docling:5001`

To fall back to Tika only, change the engine to **Tika** and set URL to `http://tika:9998`.

### Using audio in Open WebUI (optional Gemma 4 E4B)

Gemma4 E4B supports audio input natively. To send audio:
1. In Open WebUI, click the microphone/attachment icon in the chat input
2. Upload or record an audio file (WAV, MP3, or M4A)
3. The model receives it as a multimodal token — no transcription step needed

> Open WebUI may also have its own STT (speech-to-text) pipeline configured separately. The audio token path above sends the raw audio directly to the model; the STT pipeline transcribes first and sends text. Both work with this setup.

---

## Known Issues

### Gemma4 vision returns `<pad>` tokens under FP16 (vLLM issue #40290)

**Symptom**: All image inputs return only `<pad>` tokens regardless of the image content.

**Root cause**: Gemma4's SigLIP vision encoder is stored in BF16 in the model checkpoint. When vLLM loads the model in FP16 (its default), the standardize step in the vision tower overflows, producing degenerate embeddings that cause the LLM to output the pad token for every position.

**Fix**: Always use `--dtype bfloat16` for any Gemma4 model served via vLLM. This applies to all sizes — E4B, 31B AWQ, etc. Check that the layer you start includes this flag.

**Gemma4 31B AWQ**: The commented-out `vllm-gemma4-31b` block is preserved for reference. Beyond the fp16 vision bug, the 31B AWQ model is also limited to ~11K context on a single 48 GB A6000 due to KV cache memory pressure after weights are loaded. The E4B model at 128K context is the recommended replacement.

---

## Troubleshooting

- **OOM on startup**: Reduce `--max-model-len` or `--gpu-memory-utilization`. The E4B model at 128K context uses ~33 GB of KV cache headroom on a 48 GB GPU — reduce `--max-model-len` to 65536 to free ~16 GB.
- **Gemma 4 stuck downloading**: its first start downloads from Hugging Face. Check `docker compose logs -f vllm-gemma4-e4b`. Ensure `HUGGING_TOKEN` is set and the model terms are accepted.
- **Connection refused on a model port**: vLLM takes 3–10 minutes on first start (compile cache is cold). Wait for `Application startup complete` in the logs.
- **Docling slow on first PDF**: The ONNX vision models warm up on first use — subsequent requests are faster.
- **Open WebUI not using Docling**: Go to Admin → Settings → Documents and verify the engine is set to Docling.
- **Services can't reach each other**: All services must be on the `oi_net` network. Check with `docker network inspect run_openwebui_oi_net`.
- **Wrong GPU used**: Verify `CUDA_VISIBLE_DEVICES` in each service. Use `CUDA_DEVICE_ORDER: PCI_BUS_ID` (already set in `x-common-env`) so GPU indices match `nvidia-smi` output.

## Local coding agents and the models for them

Question: **which model that fits on one 48 GB GPU can build a real application on its own, offline?** Each candidate is served with vLLM,
driven by [OpenCode](https://opencode.ai) with no human help, and given the same job: build a home-lab project board (SvelteKit, FastAPI,
PostgreSQL, Docker). Time, tokens, nudges, code churn, independent test gates and screenshots are recorded for each.

- **Which model for which job** (coding, image labeling, video; speeds and accuracy measured here): [`docs/MODEL_GUIDE.md`](docs/MODEL_GUIDE.md)
- **The comparison** (summary table, walkthrough GIFs, settings per run): [`docs/bakeoff_report.md`](docs/bakeoff_report.md)
- **How the experiment works** and how to add a model: [`docs/BAKEOFF.md`](docs/BAKEOFF.md)
- **Serving settings that make agents work** (context limit, chat template, reasoning, KV cache): [`docs/serving_for_coding_agents.md`](docs/serving_for_coding_agents.md)
- **Setting up OpenCode** (install, config, skills): [`docs/local_coding_agent.md`](docs/local_coding_agent.md)
- **Test results and vetting of third-party quantizations**: [`docs/glimmer_inkling_notes.md`](docs/glimmer_inkling_notes.md)

Try a model in a few commands:

```bash
scripts/stack.sh glimmer-gptq+glimmer-gptq-draft up -d vllm-glimmer-gptq     # Glimmer 1.5 INT4 on GPU 0, port 8018
scripts/smoke_test.sh 8018 muse-glimmer-gptq                                 # models, chat, tool call
scripts/install_opencode.sh && cd <your project> && opencode                 # see docs/local_coding_agent.md for the provider config
```

Model weights are not in this repo: `scripts/archive_models.sh models/<family>.manifest` downloads pinned, checksum-verified revisions into
a model store (default `/mnt/nas/ai/models`; set `NAS` to change it).

## Licence

AGPL-3.0, see [`LICENSE`](LICENSE). Open WebUI is not included in this repo: Hearth builds it from a separate fork, and it keeps its own licence. Models have their own licences too.

Release notes are in [`CHANGELOG.md`](CHANGELOG.md); see also [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`SECURITY.md`](SECURITY.md).
