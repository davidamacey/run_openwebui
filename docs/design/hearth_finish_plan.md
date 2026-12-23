# Finishing Hearth, the shared ntfy and OpenSuite Home (2026-12-22)

Owner request: every open item is planned and built. Home Assistant is later (owner). Each item says who does it,
where, and how it is checked. Standards that apply: shell, python, docker and svelte rules; public-repo scan on every
commit (this repo is public); tests seen failing before the fix; no secrets, LAN addresses or the owner's domain in
tracked files.

| # | Item | Who / where | Check |
|---|---|---|---|
| 1 | Ring Detector publishes through the shared ntfy | ringdetector agent, its repo (steps mailed 2026-12-23 03:57Z) | a camera event reaches the phone on `<prefix>-ring`; its own ntfy stopped |
| 2 | OpenSuite Home v0 (one page for every app) | agent, new repo `/mnt/nvm/repos/OpenSuite`, plan `open-suite/docs/plans/opensuite-home.md` | its plan's checks, browser look at 1440/430 px |
| 3 | Hearth tool `opensuite_apps` ("what apps do we have", "is the camera up") | coordinator, after 2 lands: `hearth/webui/tools/opensuite_apps.py`, Family only, registered like the other tools | unit tests on a fake `/v1/apps`; live call inside hearth-webui |
| 4 | Public-repo prep | lane `public-prep` in `.claude/worktrees/public-prep` | see section 4 |
| 5 | Glimmer on whichever A6000 is free | coordinator: `compose/glimmer-gptq.yaml`, `scripts/hearth.sh` | see section 5 |
| 6 | Docs-site screenshots (20 slots, `docs-site/README.md`) | coordinator, once Glimmer runs | each slot filled from the live app at 1440 px; site builds |
| 7 | Full OpenSuite portal | planned (`open-suite/docs/plans/opensuite-portal.md`); needs OpenTranscribe and OpenAudio P2. OpenAudio (2026-12-23): P2 not before mid-January 2027, after its 0.2.0 and a Rust inference engine | waits for both producers; OpenSuite Home (2) is the first piece in the same repo |
| 8 | Cloudflare API token removed | owner: dashboard → API Tokens → delete `hearth-edge`, and the `CLOUDFLARED=` line | `scripts/edge.sh cloudflare --dry-run` then says the token is missing |

## 4. Public-repo prep (lane)

1. `LICENSE`: AGPL-3.0, text copied from `/mnt/nvm/repos/OpenAudio/LICENSE` (same as the other Open* repos). README
   licence line. Open WebUI itself is not vendored here; the fork lives in its own repo.
2. `.env.example` matches the code: every variable that `docker-compose.yaml`, `compose/*.yaml`, `scripts/*.sh` and
   `scripts/*.py` read from `.env` is listed with a placeholder and one comment, grouped by what it is for; nothing is
   listed that nothing reads. Use the `env-audit` skill. Add a guard test
   (`tests/hearth/unit/test_env_example.py`) that fails when compose uses a `${VAR}` that `.env.example` does not list.
3. `scripts/hearth_env_init.sh` leaves no `change_me` placeholder: generate random values for secrets it owns
   (`openssl rand`), keep asking for the ones only the owner knows. Test with a temp dir.
4. `docs/HEARTH.md`: say to pull the vLLM-Omni image before first start (name and tag from the compose file).
5. `docs/HEARTH_SERVING.md`: make its profile table agree with `hearth/registry.yaml` (the registry is the source; add a
   test that the table rows match the registry's profiles).
6. `docs-site`: `npm audit` findings: upgrade within the Docusaurus major in use; list what stays and why in
   `docs-site/README.md`.
7. History scan before any push: `gitleaks git` over the whole history and the repo's public-repo scan over every
   commit (`git log -p`), looking for private IPs (10.x, 192.168.x, 172.16-31.x), e-mail addresses, the owner's
   domain, tokens. Report hits with commit ids; do not rewrite history (the owner decides).

Light checks only (unit tests, lint, hooks on touched files). The coordinator runs the full suite and `--all-files`.

## 5. Glimmer on a free A6000

- `compose/glimmer-gptq.yaml`: `CUDA_VISIBLE_DEVICES: "${GLIMMER_GPU:-0}"` and the same for the drafter layer;
  `GLIMMER_GPTQ_GPU_UTIL` stays the knob for memory.
- `scripts/hearth.sh check_gpu_free` checks the card in `GLIMMER_GPU`, not GPU 0.
- Book the card over relay first (OpenTranscribe has priority; ringdetector uses ~0.5 GB on GPU 2). With another
  tenant on the card, lower `GLIMMER_GPTQ_GPU_UTIL` so vLLM's share plus the tenant fits (0.94 of 48 GB is 45 GB).
- Check: Hearth answers a Family chat with Glimmer; `nvidia-smi` shows it on the chosen card; the yield watchdog
  watches that card.
