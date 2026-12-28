# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Fixed
- The status feed reports a sound or voice model as `available: false` when its app says so; before, only the app's `reason` came through. Needs the rebuilt gateway image.
- Speech, conversations and cleaned recordings play in the chat. Their player was an HTML embed, which is sandboxed and sends no sign-in cookie, so the file was refused (401) and showed `0:00`. The tools now add the saved file to the reply, and our Open WebUI branch plays it with native controls. Needs both the rebuilt image and `hearth_configure.py --only tools`.
- Library > Media shows the length of audio, lists audio models in its filter and shows a file's licence and origin when it has them; the list is paged by cursor.

### Changed
- Configure fills the transcripts tool's household account: `default_username` from `OT_HEARTH_USERNAME` and `default_password` from `secrets/ot_hearth_password` (or `OT_HEARTH_PASSWORD`), so the family no longer has to sign in to OpenTranscribe in the tool's settings.
- `hearth_photos` 0.1.1 shows OpenProcessor 0.8's thumbnails: their address now carries a cache tag (`?c=<hex>`), which the check accepts and the request leaves off. Configure fills the tool's household key from `secrets/op_key_core` (or `OP_HEARTH_KEY`) and its library from `OP_HEARTH_LIBRARY`.
- The photos tool reaches OpenProcessor's api on its own port on Hearth's network (`http://openprocessor-api:8000`; 4603 is only its port on the server), and its links open Cropwright over HTTPS on 5184, the only scheme Cropwright serves.
- `hearth_opensuite` 1.2.0 matches OpenSuite's tool again: it can ask for documents (`kind=doc`).

### Added
- A nightly backup of Hearth: Open WebUI's data and the branches that exist only on the server (`scripts/hearth_backup.py`, `systemd/hearth-backup.timer`), the last 14 kept (`docs/HEARTH.md`).
- LTX-2.5 is marked home use only, like FLUX.3, so apps that export its videos warn.
- Speech calls OpenSpeakers by its stable name, `openspeakers-api`.
- `hearth.sh transcripts up` succeeds when OpenTranscribe's own compose file already put its backend on Hearth's network.
- Speech to text can run on OpenTranscribe's shared audio engine (`HEARTH_AUDIO_ENGINE=shared`, off by default): dictation and uploaded recordings, with Hearth's own client secret. `hearth.sh up` then adds `compose/hearth-engine.yaml`, and the status feed says why when the engine cannot be used. Speech output stays with OpenSpeakers, and each service now gets only its own key. Needs the rebuilt gateway image, then `hearth_configure.py --only speech`. Recordings longer than about 11 hours fail (`docs/HEARTH.md`).
- Music and sound effects in the chat (`hearth_sounds`, Family only): `make_music`, `make_sound_effect` and `media_job` through OpenSoundRoom. The sound plays in the chat, is kept in the library with its model, revision, licence, prompt and seed, and a slow job hands back its link after 45 seconds. Setup: `docs/HEARTH.md`, "Music and sound effects".
- The gateway passes OpenSoundRoom's job API through under `/v1/sound`, so other apps need only Hearth's address and key. The registry has a `sound` kind with the two default models, and each service entry names its own token (`token_env`). `OPENSOUNDROOM_API_TOKEN` is read from `../OpenSoundRoom/secrets/api_token` when unset.
- `hearth_documents` (Family only): search the household's documents in OpenPapers and read up to 3 pages of one, as the person asking (`OPENPAPERS_HEARTH_PEOPLE`), cited as `[title p. N]`; documents marked sensitive never reach the chat. A `checkout` test fails when the copy drifts from OpenPapers' tool. The token is read from the git-ignored `secrets/openpapers_hearth_token` (`docs/HEARTH.md`, "Documents").

## [0.1.0] - 2026-12-23

The first release of Hearth, with the model layers, model archive and coding-agent work beside it. Hearth's chat runs on Claude Haiku 5.5 through the Anthropic API (the local model is optional), and the home sign-in gate ships off by default. No container images are published. Hearth's Open WebUI image is built from our branch `feat/media-gallery`, which is not published yet, so the full Hearth setup cannot be built from this repository alone.

### Security
- `hearth_configure.py --dry-run` masks connection key lists.
- The sign-in gate's Traefik asks Authelia by a fixed address instead of a name, which another app's container could have taken; `scripts/gate.sh check` (G-12) tests that each app name reaches only that app's container. An existing `gate_<id>` network that is not as the gate makes it is refused, and `up` warns that OpenID Connect sign-in needs the production certificate.
- Every Trivy allowlist entry needs an expiry date (`exp:YYYY-MM-DD`); an expired or missing one fails the gate.
- Hearth allows only its own address as a browser origin (`CORS_ALLOW_ORIGIN`; Open WebUI defaults to `*`, which lets any open page read a signed-in user's chats). `HEARTH_CORS_ORIGINS` lists more than one.
- Private addresses in committed container logs and test results under `docs/` are masked as `<private-ip>`.

### Added
- One sign-in through a home gate, off by default (`HEARTH_SSO=1`, `compose/hearth-sso.yaml`): Hearth takes the person and their Family or Kids group from the gate's headers, only with the gate's secret, and listens on `127.0.0.1` only. `scripts/hearth.sh` refuses to start it without the secret file or with an image that does not check it.
- `hearth_configure.py --only sign-in`: sign-up closed, new people get role `user`, and a report of accounts whose e-mail no gate user has and of Hearth groups the gate's group sync would empty. With `HEARTH_SSO=1` the script signs in on the loopback port with the gate's secret.
- `scripts/hearth_family_test.py --gate` signs in at the gate.
- One sign-in for the household's apps on the home network (`gate/`, `scripts/gate.sh`, `docs/GATE.md`): Traefik with a wildcard certificate by DNS-01, Authelia and Valkey, in their own compose project `hearth-gate`. It starts only when you run it; no app is behind it yet.
- `scripts/edge.sh check` also tests that the Cloudflare tunnel routes ntfy only and is off the gate's networks.
- The gate has one internal network per app (`gate_<id>`) instead of a shared one, so no app's service names reach another; Hearth joins `gate_hearth`. OpenTranscribe signs in against the gate by OpenID Connect, not by headers (`docs/GATE.md`).
- A weekly scan of the sign-in gate's images (`gate-images` workflow, `scripts/release/trivy_images.sh`) and weekly Dependabot updates.
- Documentation site (`docs-site/`, Docusaurus), published to GitHub Pages from `main`, with a releasing page.
- `VERSION`, `SECURITY.md`, `CONTRIBUTING.md`, issue and pull request templates and `CODEOWNERS`. CI runs the hooks and the offline unit tests (tests that need a sibling checkout are marked `checkout` and run on the development machine) and checks external links weekly.
- `hearth_opensuite` (Family only): search across recordings, photos and videos through OpenSuite, and which of the house's apps are up. Optional: without `OPENSUITE_TOOL_TOKEN` it answers that it has no access. The Hearth prompt names it and stays under its 270-word budget.
- `HEARTH_GLIMMER_GPU` and `HEARTH_GLIMMER_GPU_UTIL` move Hearth's Glimmer to another card when its profile's card is taken; render checks both, and the start guard checks that card.
- `LICENSE` (AGPL-3.0, like the other Open* apps). `tests/hearth/unit/test_env_example.py` fails when compose reads a setting `.env.example` does not list.
- `scripts/edge.sh cloudflare` (`scripts/edge_cloudflare.py`, Cloudflare's Python SDK 5.11.0): the tunnel, route, DNS record and bypass-cache rule by API from one narrow token (`CLOUDFLARED` in `edge/.env` or `.env`), idempotent, with `--dry-run`. `scripts/edge.sh init|rotate phone --generate-phone-password` makes an easy-to-type phone password; `scripts/edge.sh app-env` writes an app's address and token again. `docs/REMOTE_ACCESS.md` records the phone setup and the three causes of "not authorized" (topic prefix, login, Cloudflare's Browser Integrity Check).
- `hearth-edge` (`edge/compose.yaml`, `scripts/edge.sh`, `docs/REMOTE_ACCESS.md`): one ntfy for every app on the server, deny-all with a read-only phone account and a write-only token per app, its web app off, a loopback port for scripts on the server (`scripts/edge.sh notify`), and a Cloudflare tunnel that reads its token from a file. `scripts/edge.sh init|add-app|rotate|check` manage the accounts without printing secrets; Hearth's gateway joins it through `compose/hearth-ntfy.yaml`.
- Web search for the Family group through a local SearXNG service (`hearth-searxng`): strict SafeSearch, locked-down container on Hearth's network only, `hearth_configure.py --only search`; the Hearth model decides when to search.
- Memory for the Family group: Hearth remembers what each adult tells it (Open WebUI memories, recalled with the local embedding model); Kids have no memory right.
- Status alerts: the gateway sends one ntfy notification when a service or app goes down and one when it is back (`HEARTH_NTFY_URL`, `HEARTH_NTFY_TOKEN`).
- Hearth gateway `GET /v1/hearth/connections`: health (up, degraded, down, not running) of every service and app the chat tools use, from a new `connections:` section in `hearth/registry.yaml`; probed together, cached 15 s (`docs/HEARTH_SERVING.md`).
- Hearth Build (`docs/HEARTH_BUILD.md`): an admin-only Open WebUI machine where OpenCode on Glimmer turns an idea into a saved, tested project. Sandbox image and compose layer, egress proxy that refuses private networks, system OpenCode config, project helpers, an export of the owner's standards and skills, `scripts/hearth.sh build-sandbox`, and a nightly bundle backup (timer not installed by default).
- OpenCode (`opencode/opencode.jsonc`): web search (Exa) and web fetch are on, for current documentation. The bake-off repo keeps web search off.
- Hearth platform: Open WebUI built from our v0.14.3 branch (`scripts/hearth_webui_build.sh`) with the `compose/hearth.yaml` overlay (LAN, accounts with approval, image, video and document settings), Docling cu13 pinned on GPU 0, Tika pinned by digest, the compose project pinned to `run_openwebui`, and a restart policy that brings the set back after a reboot.
- Gallery (sidebar and Library > Media) and a Models panel with search, capability labels and load state, in our Open WebUI branch; every change to it is listed in `docs/HEARTH_FORK.md`.
- Shared GPU leases (`docs/HEARTH_SERVING.md`, "GPU leases"): image and video models start on whichever allowed card has the most free memory, and leave a card another app reserves. On by default where the shared lease tool is set up.
- `scripts/hearth_configure.py`: idempotent setup of image and video connections, speech (default model and voice), default permissions, tools with valves and model presets through Open WebUI's admin API, with `--dry-run`; unit tests in `tests/hearth/unit/`.
- Hearth Kids, a child-safe assistant preset, and Family and Kids groups set up by `hearth_configure.py`: models and tools are granted to groups instead of everyone, new accounts start in Kids, the system prompt, chat controls, web search and code interpreter are for Family only, and `--kid-test-user` creates a children's test account. Accounts that existed before must be added to a group.
- `scripts/hearth_fork_check.sh` (does our Open WebUI branch rebase onto a newer tag) and `scripts/hearth_family_test.py` (phone-sized browser test of the two family prompts and the gallery).
- Documentation: `docs/HEARTH.md`.
- Chat tool `generate_conversation` (`hearth_conversation`): a back-and-forth between up to four preset or saved voices becomes one audio file in the chat and Library > Media. `generate_speech` speaks a saved voice by name with a model that can copy voices.
- Chat tool `hearth_photos` (adults only): search and ask about the OpenProcessor photo library and its curation projects, read-only, with an optional `compose/hearth-photos.yaml` network overlay (`scripts/hearth.sh photos up`, `HEARTH_PHOTOS=1`); see `docs/HEARTH.md`.
- Chat tool `hearth_camera` (adults only): ask OpenRingDetector who is at the house, who or what came by, visits and payments, and see an event's picture, with links into the ring detector's web app; read-only, key `RING_DETECTOR_READ_TOKEN`; see `docs/HEARTH.md`.
- Reading a transcript or summary, and showing one photo, attach the app's page as a source under the answer (an Open WebUI citation event), so the link is there even when the model leaves it out of its words.
- Links from the transcripts and photos tools open on a phone: they default to Hearth's own host with the app's published port (5173, 5184); `HEARTH_TRANSCRIPTS_WEB_URL` and `HEARTH_PHOTOS_WEB_URL` override them.
- Chat tool `hearth_transcripts` (adults only): search and read what OpenTranscribe knows (words said, transcripts, summaries, speakers) with numbered results and deep links that open the recording in OpenTranscribe at the right moment, read-only, signing in with an ordinary OpenTranscribe account; `scripts/hearth.sh transcripts up|down` (`HEARTH_TRANSCRIPTS=1`) attaches OpenTranscribe's backend to Hearth's network; see `docs/HEARTH.md`.
- Chat tool `hearth_recordings`: clean an attached recording, pull one sound out of it, say who spoke when and transcribe it (OpenAudio).
- Model layers for Muse Glimmer 1.5 (BF16 two-card, community FP8, community GPTQ INT4 with Meta's drafter, INT4 GGUF on llama.cpp), Inkling 2 Mini, Gemma 4 (31B and 12B QAT INT4), Qwen3.8-27B (FP8 and INT4) and Qwen4-35B-A3B (community INT4 on the official `qwen4` vLLM image), started with `scripts/stack.sh`.
- Model archive: pinned, checksum-verified downloads from manifests (`scripts/archive_models.sh`, `models/*.manifest`), vetting scripts for third-party quantizations, and a model test matrix with saved results.
- Local coding agent setup: OpenCode install and local-only config (`opencode/`), serving settings for agents, and a tool-call loop probe.
- Coding-agent bake-off (paused after the first full build; Glimmer 1.5 INT4 is the reference): the LabBoard job definition (spec, prompt, standards), an unattended runner with independent gates and acceptance checks, a queue runner, per-run settings capture, walkthrough GIF tooling and a generated comparison report.
- Documentation: model guide, bake-off guide, serving guide, documentation index.

### Changed
- **Hearth's chat runs on Claude Haiku 5.5 through the Anthropic API.** The Hearth, Hearth Code and Hearth Kids presets sit on `claude-haiku-5-5`, and `hearth_configure.py --only claude` adds the Anthropic connection (key from `ANTHROPIC_API_KEY`, or OpenSuite's `secrets/llm_api_key`). Chats with the assistants are now sent to Anthropic.
- **The local chat model is off by default.** `scripts/hearth.sh up` starts Glimmer, and checks its GPU, only with `HEARTH_LOCAL_CHAT=1`; `build-sandbox up` needs it. While it is off the model is shown as unavailable and its connection row is left out. Rebuild the gateway image (`scripts/hearth.sh build`). A Glimmer already running is not stopped by `up`.
- `scripts/hearth.sh render` and `models` read `.env`.
- `hearth_opensuite` 1.1.0 matches OpenSuite's tool again: it knows the Ring Detector app and sends its token for the app list too, which the home gate needs; a `checkout` test fails when the two drift.
- Gemma 4 E4B moved from `docker-compose.yaml` to the optional overlay `compose/gemma4-e4b.yaml` (GPU from `GEMMA4_E4B_GPU`, no restart policy); the base file points Open WebUI at Glimmer. Docling no longer uses GPU 1 and no service publishes a port on all interfaces except Open WebUI and the Gemma overlay.
- README restructured around the two purposes: the Open WebUI chatbot and local coding agents.
- Gemma 4 31B layer defaults reflect what one 48 GB card can hold for a single request (47,104 tokens); fp8 KV cache is refused on Ampere GPUs.
[Unreleased]: https://github.com/davidamacey/run_openwebui/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/davidamacey/run_openwebui/releases/tag/v0.1.0

