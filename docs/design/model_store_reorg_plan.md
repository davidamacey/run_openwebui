# Model store reorganization: `/mnt/nas/models` into `/mnt/nas/ai/models`

Status 2026-12-20: executed (all 29 moves, 5 duplicate sets held for the owner). Current state: `docs/model_inventory.md`.

Owner decision 2026-12-20: one models root, `/mnt/nas/ai/models`, organized by family with cards; duplicates found and held for
deletion; paths in projects are fixed afterwards with grep. Builds on the earlier plan in
`run_deepstream/docs/design/nas-datasets-models-reorg_plan.md` and keeps its rules.

## Rules (from that plan, still in force)

1. Whole-folder renames only (`mv` on one device: `/mnt/nas/models` and `/mnt/nas/ai/models` are the same filesystem, device 2305,
   so nothing is copied and a move takes no time). Hugging Face caches keep their relative `snapshots/ -> blobs/` links.
2. Nothing is deleted. A verified duplicate is moved to `/mnt/nas/ai/models/_duplicates_to_delete/` for the owner to remove.
3. No new symlinks. Every move is logged as `src<TAB>dst` in `/mnt/nas/ai/models/_moves/20261220_MOVES.tsv` (swap the columns to undo).
4. Before each move: source exists, target does not, same device. A failure is logged and the run continues.
5. OpenTranscribe and OpenProcessor are working projects: their model folders stay where they are
   (`/mnt/nas/models/openprocessor`, `/mnt/nas/models/hf_vllm_models`, and everything under `/mnt/nas/ai/models/{opentranscribe,openprocessor}`).
6. Caches (`vllm/`, `vllm_compile_cache`, `gpt-oss-cache`) and `ollama_work` scratch stay for now; the HF-cache bookkeeping in `vllm/`
   (`token`, `modules`, `xet`) is never read.

## Layout

```
/mnt/nas/ai/models/
  (existing, unchanged)  muse-glimmer-1.5/ muse-glimmer-1.0/ inkling-2-mini/ qwen/ gemma-4/ opentranscribe/ openprocessor/ dsva/ ...
  gpt-oss/hub/           models--openai--gpt-oss-120b, models--openai--gpt-oss-20b          (HF cache layout: set HF_HUB_CACHE here)
  llama-3/hub/           models--meta-llama--Llama-3.3-70B-Instruct, Llama-3.2-11B-Vision, Llama-3.2-11B-Vision-Instruct
  llama-2/               <- /mnt/nas/models/llama          (Meta Llama 2 originals, download.sh, licence)
  code-llama/            <- /mnt/nas/models/codellama
  mistral/hub/           models--mistralai--Mistral-7B-Instruct-v0.2, ...Mixtral-8x7B-Instruct-v0.1, TheBloke dolphin-2.7 AWQ
  gemma-4/hub/           older Gemma 4 caches: google E4B, QuantTrio 31B AWQ, Chunity E4B AWQ
  qwen/qwen2.5-7b-config-only/   <- /mnt/nas/models/Qwen/Qwen2.5-7B
  ollama/                <- /mnt/nas/models/ollama   (holds Ollama's private key: never copy or serve)
  image/                 comfyui, comfyui_flux, stable-diffusion, stable-diffusion-xl, stable-diffusion-models
  video/                 ltx-2.3
  speech/                vibevoice, open_speakers, tts-candidates, fish-speech, open_audio, open_audio_checkpoints, speechbrain, wespeaker
  _duplicates_to_delete/ gpt-oss-20b-huggingface-hub   (same weight blobs as gpt-oss/hub copy; different small snapshot)
  _moves/                MOVES.tsv log
```

Known duplicate left in place on purpose: `Chunity/gemma-4-E4B-it-AWQ-4bit` also lives in `/mnt/nas/models/hf_vllm_models`, the
OpenTranscribe LLM test cache (rule 5).

## After the moves: fixing paths (separate step, per project)

`rg -n "/mnt/nas/models" <repo>` lists every reference; the map old to new is the MOVES.tsv. Known users: VibeVoice (speech/vibevoice),
open_speakers, run_stable_diffusion, run_comfyui_flux, run_ollamawebui (ollama/), triton-api `docker-compose.killboy.yml`
(HF cache `/mnt/nas/models/vllm/` now lacks the moved models: point `HF_HUB_CACHE` at the family `hub/` folders or keep a
`hub` that lists them), run_deepstream docs, TOTD `docs/data/MODELS.md`. No project was edited by this reorganization.

## Verification

Every destination exists with the source's size (`du -sb` before and after), source paths are gone, MOVES.tsv has one line per move,
`relay`-visible projects were told. Cards: one `MODEL_CARD.md` per new family folder; `README.md` index updated.
