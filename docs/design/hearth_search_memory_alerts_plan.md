# Hearth: web search, memory and status alerts

Owner request 2026-12-22: free and safe web search, memory in Hearth, status alerts through the ntfy server the ring
detector already runs. All three for the Family group only; Kids get none of them.

## Sources read

- Open WebUI web search, SearXNG section: https://docs.openwebui.com/features/web-search/ (engine `searxng`, query URL
  is the `/search` endpoint, SearXNG must allow the `json` format or searches fail with 403).
- SearXNG settings: https://docs.searxng.org/admin/settings/settings_search.html (`safe_search` 0/1/2, 2 is strict;
  `formats`), https://docs.searxng.org/admin/settings/settings_server.html (`secret_key`/`SEARXNG_SECRET`,
  `limiter` needs valkey, `public_instance`, `image_proxy`), https://docs.searxng.org/admin/installation-docker.html
  (image `searxng/searxng`, port 8080, config in `/etc/searxng/`).
- Open WebUI memory: https://docs.openwebui.com/features/memory (permission `features.memories`, `ENABLE_MEMORIES`,
  the model saves and recalls through builtin tools with native function calling and the model's `memory` capability).
- ntfy publishing: https://docs.ntfy.sh/publish/ (POST to `<server>/<topic>`, headers `Title`, `Priority` 1-5, `Tags`,
  `Click`).
- Our Open WebUI v0.14.3 source (`/mnt/nvm/repos/open-webui`): `routers/retrieval.py` `WebConfig` and
  `update_rag_config` (POST `/api/v1/retrieval/config/update` with a `web` object); `utils/tools.py` (search and memory
  tools need the model capability, the chat feature and the user permission); `utils/memory.py`
  `memory_context_enabled` (recall also re-checks `features.memories`); `Chat.svelte` (a user's memory switch defaults
  to the global `enable_memories`).

## 1. Web search (SearXNG)

- Service `searxng` in `compose/hearth.yaml`, image pinned by digest, on `oi_net` only (no host port), read-only
  settings file `hearth/searxng/settings.yml`: `use_default_settings: true`, `search.safe_search: 2`,
  `search.formats: [html, json]`, `server.limiter: false` (no valkey; only Open WebUI reaches it),
  `server.public_instance: false`, `server.image_proxy: false`. Health check on `/healthz`.
- Secret: `SEARXNG_SECRET` from `${HEARTH_DATA}/searxng/secret.env`, which `scripts/hearth.sh` creates with mode 600 on
  first use (no change to `.env`).
- `hearth_configure.py` step `search`: `ENABLE_WEB_SEARCH` true, engine `searxng`, query URL
  `http://searxng:8080/search`, 5 results, 2 concurrent requests. Other web settings are kept as they are.
- Rights: `features.web_search` is already Family only (`ADULT_PERMISSIONS`). The Hearth preset gets the `web_search`
  capability; Hearth Kids and the hidden base model keep it off. Glimmer decides when to search (native tools).
- Registry `connections`: `searxng` health, so it shows on the connections page and in alerts.

## 2. Memory

- `features.memories` joins `ADULT_PERMISSIONS`: off by default, on for Family. Kids cannot read, save or recall
  memories (the routes and the recall path both check it).
- The Hearth preset gets the `memory` capability. Hearth Kids and the base model already have it off.
- `ENABLE_MEMORIES` stays at its default (on), so each Family member's memory switch starts on; they can turn it off
  and read or delete memories in Settings, Personalization.

## 3. Status alerts (ntfy)

- The ring detector's ntfy joins Hearth's network as `ntfy` (its `docker-compose.openwebui.yml`, owned by that repo).
- Gateway module `alerts.py`: a background task started in the lifespan (task reference kept, cancelled on stop) reads
  the connections report every 60 s. The first report is the baseline and sends nothing. A connection that was `up` or
  `degraded` and is then `down` or `not_running` on 2 checks in a row sends one alert; its return to `up` sends one
  more. A connection that was never up (an app not started) sends nothing.
- POST to `HEARTH_NTFY_URL` (default `http://ntfy/hearth-status`; empty switches alerts off) with `Title`, `Priority`
  4 for down and 3 for back, `Tags`. A failed POST is logged and retried at the next transition only.
- Tests: transitions, debounce, never-up silence, ntfy errors, switched off.

## Checks

Unit tests in `tests/hearth/unit/` (configure payloads, presets, gateway alerts, compose service), pre-commit on the
touched files, then live: a Family browser chat that searches the web, a memory saved and recalled in a new chat, a
Kids account with neither, and one alert by stopping and starting a test-only connection.

## Update 2026-12-23: the shared ntfy

Section 3 used the ring detector's ntfy on `oi_net`. The house now gets one shared ntfy, `hearth-edge`
(`docs/REMOTE_ACCESS.md`, OpenRingDetector `docs/design/remote_push_plan.md`): the gateway joins `homelab_ntfy` through
`compose/hearth-ntfy.yaml` when `HEARTH_NTFY_URL` is `http://homelab-ntfy/...`, and sends `HEARTH_NTFY_TOKEN` as a
bearer token. Rate limits stay at ntfy's defaults: the plan's exempt subnet needs a private range in the repo, and a
test showed the exemption did not apply to traffic from the host, so it was left out.
