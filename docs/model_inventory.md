# Model inventory

Last updated 2026-12-20. One models root on the NAS: **`/mnt/nas/ai/models`** (index: its `README.md`; every family folder has a
`MODEL_CARD.md` or `NAS_MODEL_CARD.md`; downloaded folders have `<revision>.sha256`). This repo holds the download manifests
(`models/*.manifest`: repo, pinned commit, destination), the compose layers that load them, the test results and this inventory.
Operational notes for the Glimmer / Inkling work are in [`glimmer_inkling_notes.md`](glimmer_inkling_notes.md); the move plan is
[`design/model_store_reorg_plan.md`](design/model_store_reorg_plan.md).

Rules: one copy of a model on the NAS outside OpenTranscribe and OpenProcessor; nothing deleted by tooling (duplicates go to
`_duplicates_to_delete/` for the owner); no new symlinks. OpenTranscribe and OpenProcessor keep their working models in their own repos'
`models/` folders; their NAS folders (`opentranscribe/`, `openprocessor/`) are organized backups and are not counted as duplicates.

## What is on the NAS now

| Folder | Contents | Size | Source | Card | Used by |
|---|---|---|---|---|---|
| `muse-glimmer-1.5/` | Meta Glimmer 1.5: BF16, drafter, INT4 GGUF, packed INT4, NVFP4, community FP8 and GPTQ INT4 | 166 GB | Meta HF repos, community uploads (vetted) | `MODEL_CARD.md` | this repo (layers `glimmer*`, `gguf`) |
| `muse-glimmer-1.0/` | Glimmer 1.0 (archive) | 97 GB | Meta | `MODEL_CARD.md` | archive |
| `inkling-2-mini/` | Inkling 2 Mini official, varloop, base, GGUFs | 165 GB | Thinking Machines Lab, ggml-org | `MODEL_CARD.md` | this repo (`gguf`, `inkling`) |
| `qwen/` | Qwen3.8-27B BF16 and FP8, Qwen4-35B-A3B FP8, Qwen2.5-7B (config only) | about 150 GB when done | Qwen org, official | cards to write after download | this repo (layer `qwen`) |
| `gemma-4/` | Gemma 4 31B, 12B (BF16, QAT W4A16, QAT q4_0 GGUF), 26B-A4B QAT GGUF | about 160 GB when done | Google, official | cards to write after download | this repo (layer `gemma4`) |
| `llama-2/`, `code-llama/` | Meta Llama 2 and Code Llama original weights | 331 GB, 299 GB | Meta | `NAS_MODEL_CARD.md` | archive |
| `ollama/` | Ollama store: dolphin-mixtral, llava, mistral, mixtral (holds a private key) | 100 GB | Ollama registry | `NAS_MODEL_CARD.md` | `run_ollamawebui` |
| `image/` | ComfyUI, Flux, Stable Diffusion 1.x checkpoints | 142 GB | third-party | `NAS_MODEL_CARD.md` | `run_comfyui_flux`, `run_stable_diffusion` |
| `video/` | LTX 2.3 22B | 118 GB | Lightricks | `NAS_MODEL_CARD.md` | LTX work |
| `speech/` | VibeVoice, OpenSpeakers caches, TTS candidates, fish-speech, open_audio, speaker models | 304 GB | third-party | `NAS_MODEL_CARD.md` | VibeVoice, open_speakers |
| `opentranscribe/`, `openprocessor/` | OpenTranscribe model exports (whisper, parakeet, diarization ...) and OpenProcessor stack assets | 73 GB, 5 GB | converted / third-party | their READMEs | OpenTranscribe, OpenProcessor (archive copies) |
| `dsva/`, `killboy-vehicle-*`, `lpr-nanov11-640`, `detect-ships`, `pig-hunter`, `orpheus` | our own trained or exported models | under 3 GB each | custom | `MODEL_CARD.md` | deepstream, killboy, LPR |

## Not yet moved (13 folders owned by root)

`/mnt/nas/models/vllm/hub/models--*` (gpt-oss 120B and 20B, Llama 3.3 70B, Llama 3.2 11B Vision and Instruct, Mistral 7B, Mixtral 8x7B,
Dolphin Mixtral AWQ, Gemma 4 E4B and E4B AWQ, Gemma 4 31B AWQ) and `/mnt/nas/models/stable-diffusion{,-xl}`. They were created by containers
running as root, so a rename needs `sudo chown superdave:superdave <folder>` first (owner step; command in the NAS `LEGACY_STORE.md`).
Then `.claude/work/nas_models_reorg.sh` (kept in the working copy, not committed) moves them to `gpt-oss/hub`, `llama-3/hub`, `mistral/hub`,
`gemma-4/hub` and `image/`. The two Gemma 4 E4B copies go to `_duplicates_to_delete/` instead, because OpenProcessor and OpenTranscribe
keep their own.

## OpenTranscribe and OpenProcessor

| | Working models (nvm) | Mounts from the NAS | NAS copies |
|---|---|---|---|
| OpenTranscribe (`transcribe-app`, `opentranscribe-cloud`) | `models/` in each repo (engine exports, huggingface, onnx, pyannote, opensearch-ml, sentence-transformers, diar-native ...) | only the dev LLM-test compose: `LLM_TEST_HF_CACHE_PATH` defaults to `/mnt/nas/models/hf_vllm_models` (Chunity Gemma 4 E4B AWQ); MinIO media at `/mnt/nas/opentranscribe-minio` is data, not models | `ai/models/opentranscribe/` (73 GB) |
| OpenProcessor | `models/` in the repo (arcface, mobileclip2, paddleocr, pe_*, scrfd, yolo ...) | none in compose files; docs of other repos point at `/mnt/nas/models/openprocessor/{vllm_hub,sam3trt_hf_hub,pytorch_models,pe_text_export}` (34 GB) | `ai/models/openprocessor/stack_assets_unique` (5 GB), `/mnt/nas/models/openprocessor` |

Neither repo was edited. When their owners agree: bring `hf_vllm_models` (10 GB) into the OpenTranscribe repo's `models/`, and OpenProcessor's
`/mnt/nas/models/openprocessor` (34 GB) either into its `models/` or under `ai/models/openprocessor/`, then update the paths in that repo.

## Duplicates found (scan 2026-12-20, size + name + first/last MB hash; 96 groups, about 170 GB)

| Where | Size | Recommendation (nothing done) |
|---|---|---|
| `image/comfyui` and `image/comfyui_flux`: the same Flux files (flux1-dev 23.8 GB, t5xxl fp16 9.8 GB and fp8 4.9 GB, ae, clip_l, lora) | 39 GB | **done**: the `comfyui` copies were moved to `_duplicates_to_delete/comfyui-copies-of-comfyui_flux/` (same relative paths, logged); to use Flux from `comfyui`, point its `extra_model_paths.yaml` at `image/comfyui_flux/ComfyUI/models`; owner deletes the holding folder |
| `ai/models/opentranscribe/` and `transcribe-app/models/` (62 files) | 78 GB | intended: the NAS folder is the backup of the repo's working models; kept |
| `vllm/hub` Gemma 4 E4B (16 GB) and Chunity E4B AWQ (10 GB) against OpenProcessor's `vllm_hub` and OpenTranscribe's `hf_vllm_models` | 26 GB | the `vllm/hub` copies go to `_duplicates_to_delete/` when unlocked |
| `stable-diffusion` and `stable-diffusion-xl` (6 files, plus 1.9 GB inside the XL folder) | 17.6 GB | inspect after the folders are unlocked |
| `transcribe-app/models` and `opentranscribe-cloud/models` (both on nvm) | 2.5 GB | OpenTranscribe's call |
| gpt-oss 20B in `huggingface-hub` | 26 GB | **done**: moved to `_duplicates_to_delete/gpt-oss-20b-huggingface-hub`; owner deletes |
| Glimmer FP8 shard 1 and BF16 shard 1 (identical unquantized weights), tokenizer files | 2.7 GB | intentional; not worth a link |

## Paths that still point at the old store (not changed)

`rg -n "/mnt/nas/models" <repo>` per repo; old to new is in `/mnt/nas/ai/models/_moves/20261220_MOVES.tsv`. Known: VibeVoice
(`speech/vibevoice`), open_speakers (`speech/open_speakers`), `run_stable_diffusion`, `run_comfyui_flux` (`image/`), `run_ollamawebui`
(`ollama/`), `triton-api/docker-compose.killboy.yml` (HF cache mount), the `run_deepstream` and `TOTD-video-game` docs, and this repo's
base `docker-compose.yaml` (Gemma from `hf_vllm_models`). Fix each when that repo is next used.
