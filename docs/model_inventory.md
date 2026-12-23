# Model inventory

Last updated 2026-12-20. One models root on the NAS: **`/mnt/nas/ai/models`** (index: its `README.md`; every family folder has a
`MODEL_CARD.md` or `NAS_MODEL_CARD.md`; downloaded folders have `<revision>.sha256`). This repo holds the download manifests
(`models/*.manifest`: repo, pinned commit, destination), the compose layers that load them, the test results and this inventory.
Operational notes for the Glimmer / Inkling work are in [`glimmer_inkling_notes.md`](glimmer_inkling_notes.md); the move plan is
[`design/model_store_reorg_plan.md`](design/model_store_reorg_plan.md).

Rules: one copy of a model on the NAS outside OpenTranscribe and OpenProcessor; nothing deleted by tooling (duplicates were held in
`_duplicates_to_delete/` and the owner deleted them on 2026-12-20); no new symlinks. OpenTranscribe and OpenProcessor keep their working models in their own repos'
`models/` folders; their NAS folders (`opentranscribe/`, `openprocessor/`) are organized backups and are not counted as duplicates.

## What is on the NAS now

| Folder | Contents | Size | Source | Card | Used by |
|---|---|---|---|---|---|
| `muse-glimmer-1.5/` | Meta Glimmer 1.5: BF16, drafter, INT4 GGUF, packed INT4, NVFP4, community FP8 and GPTQ INT4 | 166 GB | Meta HF repos, community uploads (vetted) | `MODEL_CARD.md` | this repo (layers `glimmer*`, `gguf`) |
| `muse-glimmer-1.0/` | Glimmer 1.0 (archive) | 97 GB | Meta | `MODEL_CARD.md` | archive |
| `inkling-2-mini/` | Inkling 2 Mini official, varloop, base, GGUFs | 165 GB | Thinking Machines Lab, ggml-org | `MODEL_CARD.md` | this repo (`gguf`, `inkling`) |
| `qwen/` | Qwen3.8-27B BF16 and FP8, Qwen4-35B-A3B FP8 (untested), Qwen2.5-7B (config only) | 138 GB | Qwen org, official, sha256-verified | `MODEL_CARD.md` | this repo (layer `qwen`) |
| `gemma-4/` | Gemma 4 31B, 12B (BF16, QAT W4A16, QAT q4_0 GGUF), 26B-A4B QAT GGUF, `hub/` older AWQ | 197 GB | Google, official, sha256-verified | `MODEL_CARD.md` | this repo (layer `gemma4`) |
| `llama-2/`, `code-llama/` | Meta Llama 2 and Code Llama original weights | 331 GB, 299 GB | Meta | `NAS_MODEL_CARD.md` | archive |
| `ollama/` | Ollama store: dolphin-mixtral, llava, mistral, mixtral (holds a private key) | 100 GB | Ollama registry | `NAS_MODEL_CARD.md` | `run_ollamawebui` |
| `image/` | ComfyUI, Flux, Stable Diffusion 1.x checkpoints | 142 GB | third-party | `NAS_MODEL_CARD.md` | `run_comfyui_flux`, `run_stable_diffusion` |
| `video/` | LTX 2.3 22B | 118 GB | Lightricks | `NAS_MODEL_CARD.md` | LTX work |
| `speech/` | VibeVoice, OpenSpeakers caches, TTS candidates, fish-speech, open_audio, speaker models | 304 GB | third-party | `NAS_MODEL_CARD.md` | VibeVoice, open_speakers |
| `opentranscribe/`, `openprocessor/` | OpenTranscribe model exports (whisper, parakeet, diarization ...) and OpenProcessor stack assets | 73 GB, 5 GB | converted / third-party | their READMEs | OpenTranscribe, OpenProcessor (archive copies) |
| `dsva/`, `killboy-vehicle-*`, `lpr-nanov11-640`, `detect-ships`, `pig-hunter`, `orpheus` | our own trained or exported models | under 3 GB each | custom | `MODEL_CARD.md` | deepstream, killboy, LPR |

## Image and video models (downloaded 2026-12-20, used by Hearth)

Each folder has a `MODEL_CARD.md` and a `<revision>.sha256`, verified against Hugging Face. Manifests: `models/image*.manifest`.

| Folder under `/mnt/nas/ai/models` | Model | Licence |
|---|---|---|
| `image/flux-3-image-klein` | FLUX.3 Image Klein (default) | FLUX Kommunity |
| `image/flux-2-klein-4b` | FLUX.2 klein 4B | Apache-2.0 |
| `image/flux-2-klein-9b` | FLUX.2 klein 9B | FLUX non-commercial |
| `image/flux-2-dev` | FLUX.2 dev | FLUX non-commercial |
| `image/qwen-image-2512` | Qwen-Image 2512 | Apache-2.0 |
| `video/ltx-2.5-diffusers` | LTX-2.5 distilled | LTX-2.x Community |
| `video/ltx-2.5-sidecars` | LTX-2.5 upscaler and LoRAs (not used yet) | LTX-2.x Community |

## The move is done (everything except the two projects' backups and the caches)

All language-model, image, video and speech folders from the old `/mnt/nas/models` are now under `/mnt/nas/ai/models` (log:
`_moves/20261220_MOVES.tsv`). The Hugging Face cache models are in `gpt-oss/hub`, `llama-3/hub`, `mistral/hub` and `gemma-4/hub` (cache layout;
`HF_HUB_CACHE=/mnt/nas/ai/models/<family>/hub`). What remains in the old store: OpenProcessor's `openprocessor` and OpenTranscribe's `hf_vllm_models`
(backups), caches (`vllm`, `vllm_compile_cache`, `gpt-oss-cache`) and scratch (`ollama_work`). No owner steps are open.

## OpenTranscribe and OpenProcessor

| | Working models (nvm) | Mounts from the NAS | NAS copies |
|---|---|---|---|
| OpenTranscribe (`transcribe-app`, `opentranscribe-cloud`) | `models/` in each repo (engine exports, huggingface, onnx, pyannote, opensearch-ml, sentence-transformers, diar-native ...) | only the dev LLM-test compose: `LLM_TEST_HF_CACHE_PATH` defaults to `/mnt/nas/models/hf_vllm_models` (Chunity Gemma 4 E4B AWQ); MinIO media at `/mnt/nas/opentranscribe-minio` is data, not models | `ai/models/opentranscribe/` (73 GB) |
| OpenProcessor | `models/` in the repo (arcface, mobileclip2, paddleocr, pe_*, scrfd, yolo ...) | none in compose files; docs of other repos point at `/mnt/nas/models/openprocessor/{vllm_hub,sam3trt_hf_hub,pytorch_models,pe_text_export}` (34 GB) | `ai/models/openprocessor/stack_assets_unique` (5 GB), `/mnt/nas/models/openprocessor` |

Neither repo was edited; their mounts or paths change later (a mount can simply point at the `ai/models` folder). When their owners agree: bring `hf_vllm_models` (10 GB) into the OpenTranscribe repo's `models/`, and OpenProcessor's
`/mnt/nas/models/openprocessor` (34 GB) either into its `models/` or under `ai/models/openprocessor/`, then update the paths in that repo.

## Still in the old store `/mnt/nas/models`: clean up later (about 62 GB)

Goal: no lingering models there. Each item waits for the project that uses it; nothing here is a duplicate of something still needed elsewhere.

| Item | Size | What it is | Used by | Later |
|---|---|---|---|---|
| `openprocessor/` | 34 GB | OpenProcessor model backups: `vllm_hub` (24 GB: Gemma 4 E4B and Qwen3-VL-4B), `pytorch_models` (4.9 GB), `sam3trt_hf_hub` (3.3 GB), `pe_text_export` (2.7 GB) | OpenProcessor; TOTD docs point at it | When OP is ready: keep what its repo `models/` needs there, move the rest to `ai/models/openprocessor/`, update OP paths, then remove the folder |
| `hf_vllm_models/` | 9.9 GB | Chunity Gemma 4 E4B AWQ (Hugging Face cache); the only copy now | OpenTranscribe LLM-test compose (`LLM_TEST_HF_CACHE_PATH`) | Move to `ai/models/gemma-4/hub/`, point that variable there (or into OT's repo `models/`), remove the folder |
| `vllm/` | 9.4 GB | Hugging Face bookkeeping: `xet` chunk cache, `modules`, `token` (a secret, never read), an empty `hub/` | triton-api `docker-compose.killboy.yml` (mounts it as the HF cache) | After that mount points at the family `hub/` folders or a fresh cache: delete (owner handles `token`) |
| `ollama_work/` | 6.3 GB | Ollama scratch | `run_ollamawebui` (check) | Confirm nothing uses it, then delete |
| `vllm_compile_cache/` | 1.5 GB | vLLM compile cache (regenerates) | triton-api | Delete, or move to `/mnt/nas/ai/cache/` if triton-api keeps using it |
| `gpt-oss-cache/` | 745 MB | torch/triton caches, root-owned (regenerate); a copy already exists in `ai/cache/gpt-oss-cache` | triton-api | Delete after the mount change (needs sudo or chown) |
| `huggingface-hub/`, `Qwen/` | 0 | empty folders | none | `rmdir` |

When all are gone, remove `/mnt/nas/models` itself. Related, not here: projects whose paths still name the old store are listed in "Paths that still point at the old store" below.

## Duplicates found (scan 2026-12-20, size + name + first/last MB hash; 96 groups, about 170 GB)

| Where | Size | Recommendation (nothing done) |
|---|---|---|
| `image/comfyui` and `image/comfyui_flux`: the same Flux files (flux1-dev 23.8 GB, t5xxl fp16 9.8 GB and fp8 4.9 GB, ae, clip_l, lora) | 39 GB | **done and deleted** (2026-12-20); to use Flux from `comfyui`, point its `extra_model_paths.yaml` at `image/comfyui_flux/ComfyUI/models` |
| `ai/models/opentranscribe/` and `transcribe-app/models/` (62 files) | 78 GB | intended: the NAS folder is the backup of the repo's working models; kept |
| `vllm/hub` Gemma 4 E4B (16 GB) and Chunity E4B AWQ (10 GB) against OpenProcessor's `vllm_hub` and OpenTranscribe's `hf_vllm_models` | 26 GB | **done and deleted** (2026-12-20) |
| `stable-diffusion` and `stable-diffusion-xl` (6 files, plus 1.9 GB inside the XL folder) | 17.6 GB | **done and deleted** (2026-12-20): identical SDXL engine files were removed from `stable-diffusion-xl`; `stable-diffusion` (used by `run_stable_diffusion`) kept them |
| `transcribe-app/models` and `opentranscribe-cloud/models` (both on nvm) | 2.5 GB | OpenTranscribe's call |
| gpt-oss 20B in `huggingface-hub` | 26 GB | **done and deleted** (2026-12-20) |
| Glimmer FP8 shard 1 and BF16 shard 1 (identical unquantized weights), tokenizer files | 2.7 GB | intentional; not worth a link |

## Paths that still point at the old store (not changed)

`rg -n "/mnt/nas/models" <repo>` per repo; old to new is in `/mnt/nas/ai/models/_moves/20261220_MOVES.tsv`. Known: VibeVoice
(`speech/vibevoice`), open_speakers (`speech/open_speakers`), `run_stable_diffusion`, `run_comfyui_flux` (`image/`), `run_ollamawebui`
(`ollama/`), `triton-api/docker-compose.killboy.yml` (HF cache mount), the `run_deepstream` and `TOTD-video-game` docs, and this repo's
base `docker-compose.yaml` (Gemma from `hf_vllm_models`). Fix each when that repo is next used.
