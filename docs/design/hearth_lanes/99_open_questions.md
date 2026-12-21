# Hearth: open questions (owner decisions and measurements)

Each item has a recommendation. **Blocks** marks the ones that stop a lane or the wave until answered.

## Owner decisions

| # | Question | Recommendation | Blocks |
|---|---|---|---|
| Q1 | The main checkout has an uncommitted `docker-compose.yaml` diff (Gemma E4B: 60000 context, 4 seqs; Ollama/WebUI data path moved to `/mnt/nas/apps/ollama/`). Commit or drop? | Commit it as its own `chore(compose)` commit before the lanes are cut; Lane A rebuilds the `open-webui` block on top anyway. | Lane A start |
| Q2 | Open WebUI data: fresh `/mnt/nas/apps/hearth/webui`, or migrate the existing `/mnt/nas/apps/ollama/webui` (root-owned, built by `:main`)? | Fresh. The old folder stays untouched as a backup; accounts are few. A newer-schema database must not be opened by the older pinned v0.14.3. | wave W4 |
| Q3 | How do family members get accounts? | Self sign-up with `DEFAULT_USER_ROLE=pending`; the owner approves once in Admin > Users. Turn sign-up off after everyone is in. | wave W7 |
| Q4 | LAN exposure: which address, HTTPS? | Bind to the server's LAN address via `HEARTH_BIND_ADDR` in `.env`; no internet exposure; a reverse proxy with TLS later if wanted. | wave W7 |
| Q5 | When can GPU 2 be used (`two-card` profile)? | Only after OpenTranscribe posts that it is released; until then `one-card`, and the docs say video may need the second card. | video part of W7 |
| Q6 | Restart policy: Hearth services and Glimmer `unless-stopped` (a family service should survive a reboot) versus the repo rule that GPU layers use `restart: "no"`. | `unless-stopped` for the Hearth set on GPU 0 only (it is ours); every other layer keeps `"no"`. | Lane A (assumed as recommended) |
| Q7 | `vllm-gemma4-e4b` in the base file has `restart: always` on GPU 2, which belongs to OpenTranscribe; after a Docker restart it grabs GPU 2. | Change to `restart: "no"` in a separate commit after checking whether the killboy workload still needs it. Not part of these lanes. | none |
| Q8 | Accept the Docker socket in `hearth-swap` (contract section 8)? | Yes, with the mitigations listed there; the alternative host process needs the same `docker` group. | Lane B (assumed yes) |
| Q9 | The gallery list uses Open WebUI's `page` + `total` paging (offset) rather than our cursor rule (`rules/database.md`). | Accept inside the fork: their pattern, a household-sized table, and an upstream-quality branch. Our own services keep cursor paging. | none |
| Q10 | Gallery privacy: each user sees only their own media, or a shared family feed? | Own only for now; a shared feed is a later, separate change. | none |
| Q11 | Image editing (`ENABLE_IMAGE_EDIT`) is off until FLUX.3 klein is shown to answer `/v1/images/edits` through llama-swap. | Keep off; turn on after the W5 check. | none |
| Q12 | Licences: FLUX.2 weights are non-commercial, FLUX.3 klein and LTX-2.x have revenue thresholds; home use only, nothing published. Cropwright (OpenProcessor) is AGPL-3.0: Lane C copies no file from it. | Confirm home-use stance; no copied code, so no licence step is needed for the fork. | none |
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

Lanes A, B, C and D can all start once Q1 is settled and W0 steps 2-4 are done; Q6 and Q8 are assumed as recommended (say so if not).
