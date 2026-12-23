# Hearth: coordinator steps and the test wave

All commands run from `/mnt/nvm/repos/run_openwebui` (main checkout, branch `feat/hearth`) unless stated. Long steps run in the background
with a bounded wait (`timeout`), never a sleep loop. GPU 0 only. Before any GPU step: `nvidia-smi` shows GPU 0 free of non-Hearth processes,
and no unread OpenTranscribe relay mail (they have priority). `.env` is written by the owner; no agent reads it.

## W0. Before the lanes start

1. The `docker-compose.yaml` diff is committed (38f4c67). Lane A step 0 moves `vllm-gemma4-e4b` into `compose/gemma4-e4b.yaml`
   (D5, closes Q1 and Q7). `git status --short` must be clean. Pull the images the lanes only inspect: `docker pull vllm/vllm-omni:v0.35.0rc1`
   (already present on this host; check with `docker image inspect`).
2. Shared Python env: `python3 -m venv .venv && .venv/bin/pip install pytest pyyaml jsonschema fastapi httpx python-multipart respx
   aiohttp aioresponses uvicorn` and record the pins in `requirements-dev.txt` (commit `build(dev): shared test environment for Hearth lanes`).
   Add `pytest.ini` (registers the `wave` marker; `pythonpath = hearth/gateway`) and `[tier.wave]` in `scripts/guards/tiers.toml`, filling the
   `unit` tier's `runs`, in the same commit; lanes only append paths (`check-tier-matrix` runs on every commit).
3. Open WebUI clone: `echo ".claude/" >> /mnt/nvm/repos/open-webui/.git/info/exclude`; `npm ci` in `/mnt/nvm/repos/open-webui` (main checkout,
   detached at v0.14.3; **Node 22 only**: the repo's `engines` rejects Node 26, so run it and every npm command there with
   `PATH=$HOME/.nvm/versions/node/v22.22.0/bin:$PATH`); `git -C /mnt/nvm/repos/open-webui worktree add .claude/worktrees/gallery feat/media-gallery`; link
   `node_modules` into it. Both `node_modules` and, if Python checks are needed for the fork's backend, `/mnt/nvm/repos/open-webui/.venv` (ruff,
   py_compile) are shared by all agents (D2); the full backend runs only in the container.
4. `git worktree add .claude/worktrees/{platform,serving,tools} -b hearth/{platform,serving,tools} feat/hearth` (three commands).
5. Spawn lanes A, B, C, D (Sonnet, medium) with their card path as the brief. Have one independent reviewer read the four cards against
   this contract first (lane-waves step 1).

## W1. Merge

`git merge --no-ff hearth/platform`, then `hearth/serving`, then `hearth/tools` into `feat/hearth` (expected conflicts: `.gitignore`,
`scripts/guards/tiers.toml`, `CHANGELOG.md`, `.env.example`: keep both sides). Lane C is already on `feat/media-gallery`. After each merge:
`pre-commit run --files $(git diff --name-only HEAD^1 HEAD)`.

## W2. Whole-tree checks (no GPU) — record pass/fail

```bash
pre-commit run --all-files && pre-commit run --all-files --hook-stage pre-push
.venv/bin/pytest -v tests/hearth/unit
python3 scripts/hearth_render.py --check && python3 scripts/hearth_render.py --profile two-card --check
for p in one-card two-card; do HEARTH_PROFILE=$p python3 scripts/hearth_render.py; \
  docker compose --env-file .claude/tmp/placeholder.env --env-file hearth/generated/profile.env -f docker-compose.yaml \
  -f compose/glimmer-gptq.yaml -f compose/glimmer-gptq-draft.yaml -f compose/hearth.yaml -f compose/hearth-studio.yaml config -q; done
cd /mnt/nvm/repos/open-webui && git log --oneline v0.14.3..feat/media-gallery && npm run check 2>&1 | tail -3   # no new errors vs the tag
```

## W3. Builds (background, about 20-30 min for Open WebUI)

`scripts/hearth.sh build` (gateway, swap, then `scripts/hearth_webui_build.sh feat/media-gallery hearth-webui:v0.14.3-hearth.1`).
Expect three images; record build minutes and sizes (`docker image ls`). `docker pull` the vLLM-Omni image and pin its digest in the render step. Downloads finished? `ls /mnt/nas/ai/models/{image,video}/*/*.sha256`.

## W4. Bring up and measure the base (owner has written `.env`; `HEARTH_PROFILE=one-card`)

```bash
scripts/hearth.sh up                      # docling, tika, vllm-glimmer-gptq, open-webui, hearth-swap, hearth-gateway
timeout 900 bash -c 'until docker inspect -f "{{.State.Health.Status}}" vllm-glimmer-gptq | rg -q healthy; do sleep 10; done'
docker logs vllm-glimmer-gptq 2>&1 | rg "KV cache size|Maximum concurrency"   # record: KV tokens at 0.55
nvidia-smi --query-compute-apps=pid,used_memory --format=csv               # record: Glimmer and Docling MiB
scripts/smoke_test.sh 8018 muse-glimmer-gptq && SMOKE_TOOLS=1 scripts/smoke_test.sh 8018 muse-glimmer-gptq
curl -sf "${HEARTH_PUBLIC_URL}/health" && curl -sf http://127.0.0.1:5001/health
scripts/hearth.sh configure --dry-run && scripts/hearth.sh configure && scripts/hearth.sh status
```
Red if: Glimmer KV smaller than one 65536-token request (then set `gpu_util: 0.60` in the registry and shrink the pool, re-run W4).

## W5. Each model alone through llama-swap (fills the registry)

For every available image model, cold then warm, against `http://127.0.0.1:8031/v1/images/generations` with the key, `size 1024x1024`:
record cold-load seconds, seconds per image warm, peak MiB (`nvidia-smi` every 2 s in the background, bounded), and open the PNG and
describe it in one line. Then video through the gateway: `POST http://127.0.0.1:8032/v1/videos` (prompt "waves rolling onto a beach at
sunset", `seconds=5`, `size=960x544`), poll, download; `ffprobe` duration ~5 s, frame count 121, and codec h264 with pixel format yuv420p (a phone may not play anything else); extract 3 frames and look at them.
Write numbers into `hearth/registry.yaml` (`vram_mb`, `expected_load_s`, `measured: true`), re-render, commit
`chore(hearth): measured memory and load times`. A model whose peak exceeds the pool becomes `unavailable` in that profile.

| Measure | Value | | Measure | Value |
|---|---|---|---|---|
| Glimmer KV tokens (0.55) | | | FLUX.3 klein cold load / warm s / peak MiB | |
| Glimmer + Docling MiB | | | FLUX.2 klein 4B cold / warm / peak | |
| Docling: 20-page PDF parse s, peak MiB | | | FLUX.2 klein 9B, FLUX.2 dev, Qwen-Image | |
| Chat first token s while an image renders | | | LTX-2.5 cold / s per 5 s clip / peak | |
| Chat first token s with a 60k-token prompt in flight | | | Open WebUI image via chat, end to end s | |
| Image asked during a video (one-card): wait s, status line says "busy" | | | LTX-2.5 on the A6000: runs or not, peak MiB (M4) | |

## W6. Open WebUI end to end (API, then browser)

1. `.venv/bin/pytest -v -m wave tests/hearth/wave` (B's live swap/gateway tests, D's tool-calling test: >= 9/10 right tool, 0 wrong tool).
2. Fork checks: `sqlite3 ${HEARTH_DATA}/webui/webui.db "EXPLAIN QUERY PLAN <the media query>"` uses the `file` user_id index; two users,
   each sees only their own media; a video's `meta.data` holds `seconds` and `size`; its `chat_file` row exists.
3. `python3 -I scripts/hearth_family_test.py "${HEARTH_PUBLIC_URL}" docs/test_results/hearth/<stamp>` (Playwright, phone viewport): both
   prompts, then `/library/media`. Screenshots (phone and desktop, light and dark): chat with the image, chat with the video, the status line
   "Loading ... on the GPU" (unload the image model first with `POST /api/models/unload/<id>` on 8031), Media grid, each filter, detail modal,
   "Open chat", "Make again". Open each screenshot and check it shows what its name says.
4. Document upload: a PDF and a photo into a chat; Glimmer answers from the PDF text (Docling) and describes the photo (vision).

## W7. The family test (a real family member, owner present)

On their own phone, on the home Wi-Fi: open `http://<server-ip>:8010`, sign up, owner approves in Admin > Users, sign in, type
"a watercolour of our dog on a beach", then "a 5 second video of waves", then open the menu > Library > Media. No settings touched, no
help given unless stuck. Record: minutes to first image, minutes to video, any word they did not understand, where they hesitated.
Pass: both results appear in chat and in Media, and the person could do it alone. Video may be "needs the second GPU" in `one-card` (the gateway answers with that sentence); then
the expected reply says so plainly, and the video part is repeated in `two-card` once OpenTranscribe agrees to a GPU 2 window (Q5).
Also after the family test: reboot the server (owner present) and check that Open WebUI, Glimmer and the Hearth set answer by themselves
within the Glimmer start time, with no command typed (D3). Run W7 as a non-admin user so tool visibility is checked.

## When red

Collect every red first. One red goes back to one lane (A: compose, env, configure, build, docs; B: registry, swap, gateway, hearth.sh;
C: anything in the fork; D: tool, presets, prompts). Re-run only the failed step plus W2. Never relax a threshold to pass.

## Cleanup (same turn as the last merge)

`scripts/hearth.sh down` if the owner does not want it left running (ask; the family test means it usually stays up).
`git worktree remove .claude/worktrees/{platform,serving,tools}`, `git branch -d hearth/{platform,serving,tools}`, `git worktree prune`;
in the clone keep `feat/media-gallery`, remove `.claude/worktrees/gallery` and any `rebase-check` worktree; remove `.claude/tmp/*` scratch,
Playwright traces and stale `hearth-m-*` containers (`docker ps -a --filter label=hearth.model`). Docker images and volumes stay for the
owner's list. One-line report: what was removed and `df -h /mnt/nvm` free space.
