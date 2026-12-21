# Prompt: clean up and update OpenSpeakers as Hearth's text-to-speech backend

Paste into a Claude Code session started in `/mnt/nvm/repos/open_speakers`. Written 2026-12-20 from the repo's own `CLAUDE.md` (v0.2.0: 11 models, `ModelManager` GPU hot-swap, Celery worker per model group, `POST /v1/audio/speech`, job WebSocket events including `loading`).

```text
Goal: bring OpenSpeakers up to date, fix what is broken, and make it a clean text-to-speech service for "Hearth", our home-lab AI studio (Open WebUI chat + image + video, see /mnt/nvm/repos/run_openwebui/docs/design/image_video_chat_plan.md for the big picture; read it, do not edit that repo). Hearth will call OpenSpeakers through the OpenAI-compatible speech API and show a "loading model" state, so the service must swap models on demand, report what is loaded, and just work.

First, plan on disk. Read CLAUDE.md, docs/PLAN.md, docs/MODELS.md, CHANGELOG.md, git log, the compose files and backend/app. Write docs/design/cleanup_plan.md (what is stale, what is broken, order of work, how each step is checked). Then execute it.

Rules
- Work on a branch (chore/cleanup-update). Conventional commits, one concern per commit, merge commits (--no-ff) only, never squash. Never push, tag or release without asking me. The repo is PUBLIC: no LAN IPs, personal e-mails, tokens or WiFi details in files or history (use placeholders); never read or print .env, HF tokens or any secret.
- Standards: bring the repo to the shared engineering standards with `python3 /mnt/nvm/repos/claude-setup/scripts/bootstrap_repo.py --target . --dry-run` and then for real (pre-commit hooks, guards, CI; read the report it prints). Hooks always on, never --no-verify. Python in a per-project venv (.venv), run tools by path, never pip install on the host. Svelte + TypeScript, npm only. Docker with `docker compose` (space). Search with rg.
- Docs and libraries first: before using or upgrading a dependency read its current official docs for the version you pin and use its built-in features; cite the pages in your notes. Do not hand-roll what a maintained library does.
- GPUs: this machine has an RTX A6000 (GPU 0, ours), an RTX 3080 Ti (GPU 1) and an RTX A6000 (GPU 2). GPUs 1 and 2 belong to another agent (OpenTranscribe) and have priority: do not touch them. GPU 0 may be busy with another model: check `nvidia-smi` first, run GPU tests with a memory cap and only when it is free, one model at a time, and stop if the relay inbox (`relay inbox`) has mail for you. Heavy CPU/IO work at nice 19.
- Model weights moved to one store: /mnt/nas/ai/models (see /mnt/nas/ai/models/README.md). Update every path, compose mount and doc; weights are mounted read-only and nothing downloads at container start (HF_HUB_OFFLINE=1). Fish Speech weights are non-commercial: keep that licence note.

Do
1. Audit and repair: build and start the stack, run the backend tests and scripts/test_all_models.py, fix every failing test and every broken model worker (record VRAM, load time and real-time factor per model in docs/MODELS.md). Fix bugs at the root; never skip, delete or loosen a test.
2. Update: base images, torch/CUDA, FastAPI, SQLAlchemy, Alembic, Celery, SvelteKit/Svelte/Tailwind and the model libraries to current stable versions (research what is current in Dec 2026, update one group at a time, test after each). Check which newer open TTS models exist and are worth adding (quality, speed, licence, VRAM on a 48 GB card): write a short comparison in docs/MODELS.md and propose, do not add everything.
3. Hearth integration contract (build and test it):
   - POST /v1/audio/speech OpenAI-compatible (model, input, voice, response_format mp3/wav/opus/pcm, speed, streaming), GET /v1/models listing every model with a stable id, GET /v1/audio/voices.
   - A model status feed: GET /api/models/status (JSON: per model state idle|loading|loaded|unloading, GPU index, VRAM used, last used, idle-unload seconds) plus the existing job WebSocket events; a cold request must wait while the model loads and report `loading`.
   - Configuration by environment: GPU_DEVICE_ID, per-model memory cap, idle-unload TTL, bind address (127.0.0.1 by default), optional API token, healthcheck endpoint.
   - One registry entry per model for Hearth (id, group, VRAM, load time, languages, licence) in configs/models.yaml, readable by other tools.
4. Docs: README quick start that works on a fresh machine, CLAUDE.md updated, CHANGELOG entry (Keep a Changelog), docs/MODELS.md with measured results, a docs/HEARTH.md describing the contract above.
5. Verify for real: generate audio with each working model through the OpenAI endpoint, listen-check by file properties (duration, sample rate, not silent) and save a short sample set under docs/samples/ (small files), run the frontend in a browser (Playwright) and confirm the pages load and generate.

Hand-back (under 20 lines): commits; tests run and their results; models working / not working and why; VRAM and speed table; the exact YAML registry entries for Hearth; what is left; anything that needs my decision (licences, models to add, tagging v0.3.0).
```
