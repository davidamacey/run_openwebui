# Hearth: open questions (owner decisions and measurements)

Each item has a recommendation. **Blocks** marks the ones that stop a lane or the wave until answered.

## Owner decisions

| # | Question | Recommendation | Blocks |
|---|---|---|---|
| Q1 | CLOSED (D5). The `docker-compose.yaml` diff was committed (38f4c67); Lane A step 0 moves `vllm-gemma4-e4b` into the optional `compose/gemma4-e4b.yaml`, keeping its settings. | - | none |
| Q2 | Open WebUI data: fresh `/mnt/nas/apps/hearth/webui`, or migrate the existing `/mnt/nas/apps/ollama/webui` (root-owned, built by `:main`)? | Fresh. The old folder stays untouched as a backup; accounts are few. A newer-schema database must not be opened by the older pinned v0.14.3. | wave W4 |
| Q3 | How do family members get accounts? | Self sign-up with `DEFAULT_USER_ROLE=pending`; the owner approves once in Admin > Users. Turn sign-up off after everyone is in. | wave W7 |
| Q4 | LAN exposure: which address, HTTPS? | Bind to the server's LAN address via `HEARTH_BIND_ADDR` in `.env`; no internet exposure; a reverse proxy with TLS later if wanted. | wave W7 |
| Q5 | When can GPU 2 be used (`two-card` profile, the owner's target: Glimmer on GPU 0, video on GPU 2)? | OpenTranscribe has priority. The coordinator asks them over relay for a window and a yield rule; nothing runs on GPU 2 until they agree. Until then `one-card`, and the docs say video may need the second card. | video part of W7 |
| Q6 | CLOSED (D3): yes. After a reboot Open WebUI, Glimmer and all Hearth services come back and are ready by themselves. | `restart: unless-stopped` on the Hearth set, GPU 0 services only; every other layer keeps `"no"`; healthchecks and `depends_on` order the start; W7 includes a reboot check. | none |
| Q7 | CLOSED (D5). `vllm-gemma4-e4b` moves to the optional overlay `compose/gemma4-e4b.yaml` with `restart: "no"`, so it no longer grabs GPU 2 after a Docker restart. | Lane A step 0. | none |
| Q8 | Accept the Docker socket in `hearth-swap` (contract section 8)? | Yes, with the mitigations listed there; the alternative host process needs the same `docker` group. | Lane B (assumed yes) |
| Q9 | The gallery list uses Open WebUI's `page` + `total` paging (offset) rather than our cursor rule (`rules/database.md`). | Accept inside the fork: their pattern, a household-sized table, and an upstream-quality branch. Our own services keep cursor paging. | none |
| Q10 | Gallery privacy: each user sees only their own media, or a shared family feed? | Own only for now; a shared feed is a later, separate change. | none |
| Q11 | Image editing (`ENABLE_IMAGE_EDIT`) is off until FLUX.3 klein is shown to answer `/v1/images/edits` through llama-swap. | Keep off; turn on after the W5 check. | none |
| Q12 | Licences: FLUX.2 weights are non-commercial, FLUX.3 klein and LTX-2.x have revenue thresholds; home use only, nothing published. The Cropwright part is CLOSED (D1): the owner wrote that code and gives it away, so Lane C copies and adapts it. | Confirm home-use stance for the model licences only. | none |
| Q13 | Upstream PR for the gallery and generation status. | Optional later: an Issue or Discussion with screenshots first (their policy, `.github/pull_request_template.md`); a PR only if a maintainer asks. The branch is kept PR-quality and rebased onto each new release (`scripts/hearth_fork_check.sh <tag>`). | none |
| Q14 | OpenSpeakers (`/mnt/nvm/repos/open_speakers`) will be cleaned up and updated in a separate agent session (the coordinator writes that prompt). | Hearth needs only the slot: a `kind: speech` registry entry, the OpenAI `POST /v1/audio/speech` shape Open WebUI's TTS calls (`AUDIO_TTS_ENGINE=openai`, `AUDIO_TTS_OPENAI_API_BASE_URL`, `AUDIO_TTS_MODEL`, `AUDIO_TTS_VOICE`), and the status feed (contract sections 6 and 10). OpenSpeakers would add that endpoint and a `status_url`. | none |
| Q15 | Better RAG. | Later. Open WebUI's built-in retrieval stays as is; Docling is the parser. Hook: `RAG_EMBEDDING_ENGINE=openai` to an embedding registry entry, or an external retriever. | none |
| Q16 | OpenCode context while Hearth runs `one-card`: 65536 instead of 131072. | Accept, and set OpenCode `limit.context` to 65536 for that profile (docs/local_coding_agent.md gets a note); 131072 returns in `two-card`. | none |

## Only a measurement can settle (all in wave W4-W6)

| # | Question | How it is measured | If it fails |
|---|---|---|---|
| M1 | KV tokens of Glimmer at `--gpu-memory-utilization 0.55` without the drafter; does one 65536-token request fit? | vLLM start log | raise to 0.60 and shrink the pool by 2.4 GB |
| M2 | Docling cu13 peak VRAM on a 20-page scanned PDF | `nvidia-smi` sampling | lower OCR batch size, or run Docling on CPU (`DOCLING_DEVICE=cpu`) |
| M3 | Cold-load time and peak of each image model with the planned offload mode on an A6000 | W5 table | try the next offload mode; else `unavailable` in `one-card` |
| M4 | Does LTX-2.5 run on Ampere at all (ConvVAE, layerwise offload, BF16), and its peak at 960x544 x 121 frames? Does vLLM-Omni find the LTX sidecars with `HF_HUB_OFFLINE=1`? | W5 video run; Lane B's image reading | lower to 768x512 or 3 s; if no setting fits, video is `two-card` only; ComfyUI headless with Open WebUI's ComfyUI video connection is the documented fallback |
| M5 | Does vLLM-Omni's LTX path honour `num_frames`/`width`/`height` from the sync form exactly? | `ffprobe` on the result | gateway passes `extra_params` instead |
| M6 | Chat latency while an image renders and while a 60k-token agent prompt is in flight | W5 table | lower `max_seqs`, or try vLLM's priority scheduling for chat |
| M7 | Glimmer's tool-call reliability for the two family prompts at `reasoning_effort: medium` | D's wave test (>= 9/10) | raise to `high`, tighten the system prompt |
| M8 | Does llama-swap's unload interrupt an image request in flight? | unload during a render | the gateway refuses unload while llama-swap reports the model busy |

## Not blocking any lane

Lanes A, B, C and D can all start once W0 steps 2-4 are done; Q8 is assumed yes (say so if not; it stays open for the owner's explicit OK).
