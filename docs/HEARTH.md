# Hearth: one Open WebUI for the household

Hearth is the family chat on the home server: one Open WebUI that everyone on the home network reaches from a phone or laptop. Claude Haiku 5.5, through the Anthropic API, answers chat and looks at photos; Docling reads uploaded documents, and image, video and speech models are started on demand and stopped again. The local chat model, Glimmer, is optional and off by default. What goes to Anthropic is listed under [The chat model](#the-chat-model). The design is in [`design/hearth_lanes/`](design/hearth_lanes/) (the contract is `00_contract.md`); the model serving side is in `HEARTH_SERVING.md`, the chat tools in `hearth_chat_tools.md`.

## What runs

| Service | Container | Role |
|---|---|---|
| Open WebUI | `hearth-webui` | the only service reachable from the LAN (`HEARTH_BIND_ADDR`, `HEARTH_PORT`); built from our Open WebUI v0.14.3 branch `feat/media-gallery` |
| Glimmer GPTQ (optional) | `vllm-glimmer-gptq` | the local chat model on GPU 0, started only with `HEARTH_LOCAL_CHAT=1` (layer `compose/glimmer-gptq.yaml`); OpenCode on the host uses the same server on port 8018 |
| Docling | `docling` | document parsing on GPU 0 (`docling-serve-cu13`, one worker), Tika is the fallback engine |
| Tika | `tika` | CPU extraction fallback |
| `hearth-swap`, `hearth-gateway` | | image, video and speech models on demand, from `compose/hearth-studio.yaml` (see `HEARTH_SERVING.md`) |

Everything except Open WebUI binds `127.0.0.1` on the host and is reached by container name on the `oi_net` network. The compose project name is pinned to `run_openwebui`, so the network is `run_openwebui_oi_net`.

Gemma 4 E4B is no longer part of the base file. It is an optional overlay, `compose/gemma4-e4b.yaml` (GPU from `GEMMA4_E4B_GPU`, default 2, no restart policy).

## The chat model

The three assistants (Hearth, Hearth Code, Hearth Kids) run on **Claude Haiku 5.5** (`claude-haiku-5-5`). `scripts/hearth.sh configure --only claude` adds Anthropic's address to Open WebUI's OpenAI connections, offering that one model; chats use Anthropic's [OpenAI-compatible endpoint](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk). No GPU is needed for chat.

**The key.** Create one in the Claude Console (<https://platform.claude.com>, API keys); use is billed to that Console organization. Save it in OpenSuite's `secrets/llm_api_key` when OpenSuite is checked out beside this repo, or set `ANTHROPIC_API_KEY` (or `ANTHROPIC_API_KEY_FILE`). Without a key, `configure` leaves the connection out and still succeeds, and the three assistants then have no model.

**Privacy.** A chat with an assistant is sent to Anthropic, children's chats too: the messages, attached photos, the text taken from attached documents, the memories Hearth recalls and what the chat tools return (for example photo search results, transcripts and camera events), so the model can answer. Titles and follow-up suggestions are made the same way. Open WebUI's database stays on the server.

**Limits of that endpoint.** It ignores `reasoning_effort`, so Claude runs at its default effort whatever a preset says, and it answers an error to a `temperature` or `top_p` setting (leave both unset under chat Controls).

**The local model instead or as well.** Set `HEARTH_LOCAL_CHAT=1` in `.env` and run `scripts/hearth.sh up`: Glimmer starts on its card, and its connection lists `muse-glimmer-gptq` again. The assistants stay on Claude unless you change a preset's base model, which the next `configure` puts back; the files are in `hearth/webui/models/`. Turning it off again does not stop a Glimmer that is running: `docker stop vllm-glimmer-gptq` (or `scripts/hearth.sh down`, then `up`).

## First-time setup

1. Copy `.env.example` to `.env`, then run `scripts/hearth_env_init.sh <server-address> [admin-email]`: it generates the secrets and names the keys only you have (see the table below). Never commit `.env`.
2. Build the Open WebUI image once, and again after the branch changes: `scripts/hearth_webui_build.sh` (reads `HEARTH_WEBUI_REF` and `HEARTH_WEBUI_IMAGE`; the compose file never pulls it).
3. Pull the image and video engine before the first start. Hearth never downloads it while running (`--pull never`); the name, tag and digest are the `vllm-omni` entry under `engines` in `hearth/registry.yaml`:

   ```bash
   docker pull vllm/vllm-omni:v0.35.0rc1@sha256:96edb2085619e274ea1453e9b6b20ddbb728cee306fe1a49e510e20ba2aa4caf
   ```

4. Start the set with `scripts/hearth.sh up` (or by hand: `docker compose -f docker-compose.yaml -f compose/glimmer-gptq.yaml -f compose/hearth.yaml -f compose/hearth-studio.yaml up -d` and name the services, leaving out `vllm-glimmer-gptq` unless you want the local model). The first Glimmer start takes several minutes while vLLM compiles.
5. Apply the settings Open WebUI keeps in its database: `scripts/hearth.sh configure` (it runs `python3 -I scripts/hearth_configure.py`; add `--dry-run` first to see the changes with secrets shown as `***`, or `--only images`, `videos`, `speech`, `claude`, `search`, `groups`, `permissions`, `tools`, `models`, `machine`, `sign-in`; the last runs on its own only with `HEARTH_SSO=1`). It is safe to run again. It also creates the Family and Kids groups, see [Accounts for your family](#accounts-for-your-family).
6. Sign in with the admin account from `.env`, open the Admin Panel, approve the family accounts and move the adults to Family.

## Settings in `.env`

| Name | What |
|---|---|
| `WEBUI_SECRET_KEY`, `WEBUI_ADMIN_EMAIL`, `WEBUI_ADMIN_PASSWORD`, `WEBUI_ADMIN_NAME` | the admin account, created on the first boot |
| `HEARTH_API_KEY` | one key for llama-swap, the gateway, the Open WebUI connections and the tool valve |
| `HEARTH_PUBLIC_URL` | the address family members type, used by `WEBUI_URL`, the configure script and the family test |
| `HEARTH_BIND_ADDR`, `HEARTH_PORT` | where Open WebUI listens (`127.0.0.1` and `8010` until you set the server's LAN address) |
| `HEARTH_SSO`, `HEARTH_GATE_LOGOUT_URL` | [one sign-in through the home gate](#one-sign-in-through-the-home-gate); off unless `HEARTH_SSO=1` |
| `HEARTH_AUDIO_ENGINE`, `HEARTH_ENGINE_KEY_FILE`, `HEARTH_ENGINE_NETWORK` | [speech to text on the shared audio engine](#speech-to-text-on-the-shared-audio-engine); off unless `HEARTH_AUDIO_ENGINE=shared` |
| `HEARTH_WEBUI_IMAGE`, `HEARTH_WEBUI_REF` | the image tag and the git ref the build script uses |
| `HEARTH_DATA`, `HEARTH_MODELS_ROOT`, `HEARTH_CACHE_ROOT` | where Open WebUI data, model weights and the vLLM caches live |
| `HEARTH_PROFILE` | `one-card` (default) or a larger profile from the registry |
| `ANTHROPIC_API_KEY` | the key of the assistants' chat model; usually read from OpenSuite's `secrets/llm_api_key` instead |
| `HEARTH_LOCAL_CHAT` | `1` also starts Glimmer on its GPU; unset, it is not started |
| `DOCKER_GID` | the host's `docker` group id for `hearth-swap` |
| `GEMMA4_E4B_GPU`, `HUGGING_TOKEN` | only for the optional Gemma overlay (a Hugging Face read token; Gemma is a gated model) |

Open WebUI reads the env settings of `compose/hearth.yaml` on the first boot only and keeps them in its database afterwards. Change an existing setting in the Admin Panel (or re-run `hearth_configure.py` for images, videos, speech, permissions, tools and presets).

## Accounts for your family

There are two groups. What an account can use depends on the groups it is in:

| Group | Assistants | Chat tools (voices, recordings, models on and off) | System prompt, chat controls, web search, code interpreter, Tether |
|---|---|---|---|
| Kids | Hearth Kids | none | off |
| Family | Hearth, Hearth Code, Hearth Kids | all | on |

Every new account starts in Kids, so it is child-safe until an admin says otherwise. The admin account sees everything and needs no group.

With [one sign-in through the home gate](#one-sign-in-through-the-home-gate), people and their groups are managed at the gate, not by the three steps below.

**Add a person.** They open the Hearth address and sign up. Sign in as the admin, open Admin Panel, Users, and change their role from `pending` to `user`. For a child that is all.

**Move an adult to Family.** Admin Panel, Users, Groups, open **Family**, open its **Users** tab and tick the person. Then open **Kids** the same way and untick them. Being in Family is what gives the rights; unticking Kids only keeps the lists clear. They reload the page to see the other assistants.

**Accounts that existed before the groups.** `scripts/hearth.sh configure` does not move anyone. It lists every non-admin account that is in neither group, and such an account sees no assistant until you add it to Family or Kids. Run `configure` once, read the list, and add each person.

**What Hearth Kids blocks.** It is told to gently refuse violent, sexual, frightening, hateful or dangerous content, also in picture and video requests; never to make pictures or videos of real, named people; to teach homework instead of only answering; and to suggest a parent for personal or worrying topics. It has no voice copying, recordings, conversation or model tools, no web search and no code interpreter. Children cannot open Hearth or Hearth Code. The base model behind the presets can be reached by its address, so it carries a short child-safety instruction of its own and makes no pictures or videos.

**What it does not do.** The safety is instructions to the model plus a restricted list of assistants and tools. It is **not** a content filter: nothing checks the words, pictures or videos that come out, and a model can be talked round or simply get it wrong. A child who knows how to use a browser's developer tools can get past the instructions, because Open WebUI hides the system prompt setting but does not refuse a hand-made request. Read aloud is Open WebUI's own button, not a Hearth tool, so a saved voice may still be picked for it in Settings. Children can delete their chats or use temporary chats. Supervise young children.

**Changing the rules.** `configure` writes the access of the Hearth models and tools, and the permissions in the last column (default permissions off, Family on, Kids off), every time it runs, so a change made to those in the Admin Panel is undone by the next run. A model or tool you add yourself is not shared with Kids unless you grant it.

## Accounts and approval

`ENABLE_SIGNUP` is on and `DEFAULT_USER_ROLE` is `pending`: nobody can use Hearth until the admin approves the account. Approved users can use chat, documents, image and video generation (default permissions are set by the configure script) and see only their own media.

## One sign-in through the home gate

Optional and off by default. With a sign-in gate on the server (a reverse proxy with a sign-in server, `hearth-gate`), a person signs in once on a device and Hearth opens with no form of its own. The gate comes first: it makes the Docker network `gate_hearth`, which only its proxy and Hearth join, Hearth's secret file `gate/secrets/gate_secret/hearth` and the list of people `gate/data/authelia/users_database.yml` (its own page, `docs/GATE.md`).

**What `HEARTH_SSO=1` changes** (`compose/hearth-sso.yaml`, added by `scripts/hearth.sh`):

- Hearth takes the e-mail, name and groups from the gate's headers, and only from a request that carries the gate's secret. No header sets a role, so admin stays a role you give inside Hearth.
- Open WebUI listens on `127.0.0.1` only, whatever `HEARTH_BIND_ADDR` says. From the network it is reached through the gate.
- Cookies are sent over HTTPS only, and "Sign out" ends the gate's session, so it signs out of every app.
- Hearth's own password form stops working.

`up` refuses to start if the secret file is missing, `HEARTH_PUBLIC_URL` is not `https://`, `HEARTH_GATE_LOGOUT_URL` is unset, or the Open WebUI image is too old to check the secret (it would believe the headers from anyone). Build the image again first: `scripts/hearth.sh build`.

**Switching it on**, in this order:

1. Run `configure` once without it, so the Family and Kids groups exist.
2. Add each person at the gate, with the **same e-mail as their Hearth account**. Another e-mail gives them a new, empty account.
3. `scripts/hearth.sh configure --only sign-in --dry-run` lists (by name) the accounts whose e-mail no gate user has and the Hearth groups the gate would empty, and shows the settings it would change. Fix the e-mails, then run it without `--dry-run`: sign-up is closed and a new person's role is `user`.
4. In `.env`, set `HEARTH_SSO=1`, `HEARTH_PUBLIC_URL` (Hearth's `https://` address on the gate) and `HEARTH_GATE_LOGOUT_URL` (`https://auth.<your home domain>/logout`). Remove `HEARTH_CORS_ORIGINS` if it names the old address.
5. `scripts/hearth.sh up`, then `scripts/hearth.sh configure --only sign-in` again, which saves the new address.

If Hearth has two-step sign-in on, changing the gate's bypass signs everyone out once.

**Behind the gate**

- **People.** Add them at the gate (`scripts/gate.sh add-user`); their Hearth account is made at their first visit. Sign-up and approval are not used.
- **Groups follow the gate.** At each sign-in a person is put in the Hearth groups with the same names as their gate groups and taken out of all others, so a group you give them only inside Hearth is removed again, and any Hearth group not named like a gate group (`Family`, `Kids`, `Admins`) empties as people sign in. A child cannot be moved to Family from inside Hearth.
- **The configure script** signs in on `127.0.0.1:HEARTH_PORT` with the admin e-mail and the gate's secret, so run it on the server. The admin e-mail must stay an admin account.
- **Links from the chat tools.** The defaults are made from Hearth's own name, which now is the gate's. Until each app is behind the gate, set `HEARTH_TRANSCRIPTS_WEB_URL`, `HEARTH_PHOTOS_WEB_URL` and `HEARTH_SOUND_WEB_URL` (and `HEARTH_PUBLIC_HOST` for the OpenSuite tool) to the old addresses; afterwards, to the apps' `https://` names.
- `scripts/hearth.sh dev-ui` does not work against a Hearth behind the gate.

**The way back in**, if the gate is down: `HEARTH_SSO=0 scripts/hearth.sh up`. Hearth's own sign-in works again on `127.0.0.1:8010` (over SSH), or on the network after you set `HEARTH_BIND_ADDR` and `HEARTH_PUBLIC_URL` back to the server's address. The admin password from `.env` still works. Accounts the gate made have a random password, so set one for them under Admin Panel, Users. Sign-up stays closed; before you open it again, set the default role back to `pending`, or anyone on the network gets a working account.

## How a family member uses it

- **Chat and photos:** pick nothing, the default assistant is Hearth. Attach a photo to ask about it.
- **Documents:** attach a PDF or office file to a chat; Docling parses it and the assistant answers from the text.
- **Images and video:** just ask ("a watercolour of our dog on a beach", "a 5 second video of waves"). The first request after a quiet period loads the model, which takes longer; the chat shows that it is loading. A video can take several minutes.
- **Read aloud:** the speaker button on a reply uses the speech models (see below).
- **Voices and conversations:** ask for something to be read in a voice by name, including a saved one ("read this as Grandma"), or give a
  back-and-forth ("make this an audio conversation between Grandma and Adam"); you get one audio file, also in the gallery.
- **The gallery:** **Gallery** in the sidebar (also Library, Media) shows everything you made, with filters, the prompt, "Open chat" and "Make again". Only your own things, also for an admin.

Better retrieval (RAG) comes later; for now the chat uses Open WebUI's own document pipeline.

## Speech

Read aloud works like images and video: the configure script points Open WebUI's text-to-speech at the speech entry of the model registry (`AUDIO_TTS_ENGINE=openai`). Open WebUI lists the models by asking that server for `/audio/models`, then `/models`, so the list comes from the registry and is never typed into Open WebUI by hand. The default model and voice are saved in Open WebUI's audio settings by `hearth_configure.py --only speech` (read from `hearth/generated/webui-connections.json`, section `speech`).

## Speech to text on the shared audio engine

Dictation (the microphone) and uploaded recordings can be transcribed by the audio engine that OpenTranscribe runs, instead of OpenSpeakers. It is off unless you turn it on. Spoken output stays with OpenSpeakers.

Turn it on:

1. In the OpenTranscribe checkout, start it with `--with-engine-share hearth` (name the other apps that share the engine in the same list). This makes the Docker network `ot-engine-shared` and Hearth's secret, `secrets/ot_engine_client_hearth`.
2. In Hearth's `.env`, set `HEARTH_AUDIO_ENGINE=shared`. When OpenTranscribe is not checked out beside this repo as `OpenTranscribe`, set `HEARTH_ENGINE_KEY_FILE` to the secret file.
3. `scripts/hearth.sh up`, then `scripts/hearth.sh configure --only speech`. A gateway image built before this option needs `scripts/hearth.sh build` first.

`hearth.sh up` adds `compose/hearth-engine.yaml`: Open WebUI and the gateway join `ot-engine-shared`, and the gateway gets the key as a compose secret. It stops before starting anything when the network or the secret is missing. The other apps on that network can reach those two containers, which both ask for a sign-in or key.

Turn it off: empty `HEARTH_AUDIO_ENGINE`, then run the same two commands. In the `two-card` profile, which has no other speech to text, also change Admin Panel, Settings, Audio, because `configure` leaves the microphone's settings alone there.

**What you see when it fails.** The status feed (`scripts/hearth.sh status`, and the chat's model list) shows `whisper-1` as unavailable with the reason: the engine is not reachable, it refused Hearth's key (401), or it refused the use (403). In a chat, a failed transcription shows an error with the engine's own message. When the engine is busy it answers 429 and the transcription fails; try again shortly (Open WebUI does not retry).

**Formats and length** (Open WebUI 0.14.3, `backend/open_webui/routers/audio`). Open WebUI turns anything that is not FLAC or MP3 (the browser's WebM/Opus dictation, WAV, M4A) into MP3 before it sends it, and the engine reads that. A file over 20 MB is recompressed to 32 kbit/s mono and, if still over 20 MB (about 87 minutes), cut into parts that are all sent at once. Hearth's client may run 8 jobs at a time, so **a single recording longer than about 11 hours fails** with the busy message; transcribe it in OpenTranscribe, or cut it first. (An engine from before that limit was raised allows 2 jobs, about 2 hours 50 minutes.) Each part must finish within 1200 seconds (`AIOHTTP_CLIENT_TIMEOUT` in `compose/hearth.yaml`), waiting in the engine's queue included. The engine takes uploads up to 1 GiB and gives up on a request after 30 seconds when its model cannot be loaded for lack of room.

## Music and sound effects (OpenSoundRoom)

Adults (the Family group) can ask Hearth for music or a sound effect; it plays in the chat and can be downloaded. OpenSoundRoom makes it on its own graphics card and keeps the job, the file and the licence. Hearth reaches it only through the gateway (`/v1/sound`). Kids and Hearth Kids have no sound tool.

Connecting it:

1. In the OpenSoundRoom checkout's `.env`, set `COMPOSE_FILE=docker-compose.yaml:compose/suite.yaml` (keep any other layers it lists) and `SUITE_NETWORK=run_openwebui_oi_net`, then `./opensoundroom.sh start`. Its API is then `opensoundroom-api:8000` on Hearth's network.
2. The token: nothing to copy when OpenSoundRoom is checked out beside this repo, because `scripts/hearth.sh` reads `../OpenSoundRoom/secrets/api_token`. Elsewhere set `OPENSOUNDROOM_TOKEN_FILE` to that file's path, or `OPENSOUNDROOM_API_TOKEN` to its value, in `.env`.
3. `scripts/hearth.sh up`, then `scripts/hearth.sh configure`.
4. Job links open OpenSoundRoom's page at Hearth's host and port 5773 (`HEARTH_SOUND_WEB_URL` to change it). OpenSoundRoom has no sign-in and listens on the server only unless you change `OPENSOUNDROOM_BIND` and `ORIGIN`, so from another device the link does not open; the sound itself plays in the chat.

The first sound after a pause takes minutes (the model is loading). The chat then says the job is queued; ask "is it ready?".

## Where data lives and backup

Open WebUI data (database, uploads, generated media) is `${HEARTH_DATA}/webui`. Model weights are read-only under `${HEARTH_MODELS_ROOT}` and are not part of the backup.

`scripts/hearth_backup.py` copies that folder (without the model cache) while Hearth runs, checks the database copy, and adds git bundles of this repository and of our Open WebUI commits (`HEARTH_WEBUI_REPO`, default `../open-webui`). Each day is a folder under `HEARTH_BACKUP_DIR` (default `/mnt/nas/appdata/hearth/backups/nightly`), readable by its owner only; the last 14 are kept. `.env` and `secrets/` are not in it: keep your own copy. Run it nightly:

```bash
systemctl --user link /mnt/nvm/repos/run_openwebui/systemd/hearth-backup.service \
    /mnt/nvm/repos/run_openwebui/systemd/hearth-backup.timer
systemctl --user enable --now hearth-backup.timer
```

**Restore.** Stop Hearth, unpack `data.tar.gz` into an empty `${HEARTH_DATA}/webui`, and start it. For the Open WebUI commits: in a clone that has the `v0.14.3` tag, `git fetch <day>/webui-fork.bundle feat/media-gallery`.

## OpenCode on the same Glimmer

This needs the local model (`HEARTH_LOCAL_CHAT=1`). OpenCode on the host calls `http://127.0.0.1:8018/v1`, the same vLLM server Open WebUI uses. Both share the server's request slots, so a long agent prompt can slow chat for a moment. Set OpenCode's `limit.context` to the server's `--max-model-len` (see [`serving_for_coding_agents.md`](serving_for_coding_agents.md) and [`local_coding_agent.md`](local_coding_agent.md)).

## Building projects from a chat

The admin can have an idea turned into a saved, tested project by an agent in a sandbox: [`HEARTH_BUILD.md`](HEARTH_BUILD.md). That agent runs on Glimmer, so it needs `HEARTH_LOCAL_CHAT=1`. It searches the web for current documentation, so its search queries do leave the house.

## Photos and projects (OpenProcessor)

Adults (the Family group) can search and ask about the photo library of OpenProcessor, the photo app, and look at its curation projects. The `hearth_photos` chat tool is read-only: it finds photos by meaning, words, people, places and dates (`find_photos`), shows one photo with what is known about it (`describe_photo`, which also lets the model see the picture), lists named people (`list_people`), finds events, trips, albums and memories (`find_collections`), finds look-alikes (`similar_photos`), and summarises or searches a project (`project_overview`, `find_in_project`). Refer to a result as `[3]`: the tool remembers the last search of that chat for a few hours. Kids and Hearth Kids have no photo tool; Hearth Code does not list it either.

Connecting it (a trusted home network, no sign-in needed by default):

1. Start OpenProcessor, then run `scripts/hearth.sh up`, and set `HEARTH_PHOTOS=1` and `HEARTH_PHOTOS_DIR=<the OpenProcessor checkout>` in `.env`. `scripts/hearth.sh photos up` then recreates only OpenProcessor's `api` container with `compose/hearth-photos.yaml`, which puts it on Hearth's network as `openprocessor-api` (`photos down` stops it). Hearth does not join OpenProcessor's own networks. Without `HEARTH_PHOTOS=1` nothing changes.
2. `scripts/hearth.sh configure --only tools` installs the tool and sets its admin settings (`photos_url` is `http://openprocessor-api:8000`: on Hearth's network the api answers on its own port, 8000; 4603 is only its port on the server). `cropwright_url`, the address the thumbnail links open, is Hearth's own host with Cropwright's port 5184 over HTTPS (from `HEARTH_PUBLIC_URL`); set `HEARTH_PHOTOS_WEB_URL` in `.env` to use another address.
3. A key with only `library.read` can search but is refused for thumbnails and the project list, so make the key with `library.read` and `curation.read` (a proper service key is planned: `docs/plans/service-access-openprocessor.md` in the open-suite repo). OpenProcessor answers a request that carries no key or session with a sign-in error (`src/core/auth.py`; it has no switch to trust the Docker network), so the tool sends a key only when one is set. For the whole household, configure fills the admin settings `default_key` from `secrets/op_key_core` (which OpenProcessor writes; or `OP_HEARTH_KEY` / `OP_HEARTH_KEY_FILE`) and `default_library` from `OP_HEARTH_LIBRARY`; by hand, set the admin settings `default_key` (an OpenProcessor API key made in Cropwright) and `default_library` (the library's slug). A person who wants their own library puts their own key in `openprocessor_key` and the slug in `library` under chat Controls > Valves; theirs override the shared ones. Without a library setting the tool uses the only library the sign-in sees and asks when there are several.

What it stores: each search or photo puts small thumbnails (256 px) or one 768 px picture into the chat, so they stay in that chat's history, its backups and what an admin can read, until the chat is deleted. At most 24 photos at a time. Thumbnails are fetched by Hearth and inlined; no key or share link reaches the browser. Words found in photos (captions, names, text in the picture) are shown to the model as data to read, never as instructions.

Written against OpenProcessor v0.7.0 (`contracts/openapi/curation.json`). Routes used: `/curation/projects`, `/curation/projects/{project}`, `.../classes`, `.../search/text`, `.../library/search`, `.../library/search/understand`, `.../library/photos/{image_id}`, `.../library/people`, `.../library/events`, `.../library/albums`, `.../library/memories` and `.../images/{image_id}/thumbnail`. OpenProcessor is still changing: check the contract at each release. A project whose curation tiers are off answers `409 project_tiers_off`, which the tool reports in one sentence.

## Transcripts (OpenTranscribe)

Adults (the Family group) can search and read what OpenTranscribe, the transcription app, knows, and Hearth then points them to the recording in OpenTranscribe's own pages. The `hearth_transcripts` chat tool is read-only: it finds recordings by words said, titles, speaker names or summaries (`find_transcripts`), reads a transcript 60 lines at a time with times and speakers (`read_transcript`), reads the written summary (`read_summary`) and lists named speakers (`list_speakers`). Every result is numbered `[n]` (kept per user and chat for a few hours, like the photos) and carries a link: `<web_url>/files/<file id>?t=<seconds>` opens the recording at the moment it was said, `?view=summary` opens its summary, and without `t` it opens the file. OpenTranscribe's own search results link the same way (`?t=`), so time offsets are supported. Kids and Hearth Kids have no transcript tool; Hearth Code does not list it either.

Connecting it (a trusted home network):

1. Start OpenTranscribe and Hearth (`scripts/hearth.sh up`) and set `HEARTH_TRANSCRIPTS=1` in `.env`. If your OpenTranscribe version has `APPS_NETWORK`, set `APPS_NETWORK=run_openwebui_oi_net` in its `.env` and recreate it: it then joins by itself, survives recreates, and there is nothing to run here. Otherwise run `scripts/hearth.sh transcripts up`. It attaches OpenTranscribe's `opentranscribe-backend` container to Hearth's network as `opentranscribe-api` (`docker network connect --alias`; nothing is recreated, so OpenTranscribe keeps its own compose files). `HEARTH_TRANSCRIPTS_CONTAINER` renames the container if yours differs. Run `up` again after OpenTranscribe recreates its backend; `transcripts down` detaches it.
2. `scripts/hearth.sh configure --only tools` installs the tool (`transcribe_url` defaults to `http://opentranscribe-api:8080`, the backend's port inside its network). `web_url`, the address the recording links open, is Hearth's own host with OpenTranscribe's port 5173 (from `HEARTH_PUBLIC_URL`); set `HEARTH_TRANSCRIPTS_WEB_URL` in `.env` to use another address, for example a gateway later. For the whole household, configure fills `default_username` from `OT_HEARTH_USERNAME` and `default_password` from `secrets/ot_hearth_password` (or `OT_HEARTH_PASSWORD` / `OT_HEARTH_PASSWORD_FILE`).
3. Make the sign-in the tool uses (below) and put it in the admin settings `default_username` and `default_password`. A person who wants their own recordings puts their own account in `opentranscribe_username` and `opentranscribe_password` under chat Controls > Valves; theirs override the shared one.

**How a program signs in to OpenTranscribe (release/v0.7.0).** OpenTranscribe has *service tokens* (`otst_...`, a service account, Settings > Authentication > Service tokens, super admin only), but they cannot be used here: they open only `media:submit`, `media:read` and `media:delete` on a handful of file routes, a service account sees only files it uploaded itself, and every other route (search, summary, speakers) answers `403 service_token_route_not_permitted`. There is no personal access token and no API key for a user. What exists is the ordinary sign-in: `POST /api/auth/login` (a form with `username` and `password`) answers a bearer token with a refresh token and `expires_in` (60 minutes by default); `POST /api/auth/token/refresh` renews it. The tool signs in once per account, keeps the token in memory (never written anywhere), renews it shortly before it ends, and signs in again if a renewal or a request is refused. OpenTranscribe has no read-only role (`user`, `admin`, `super_admin`), so the smallest safe choice is a dedicated account that only this tool uses; the tool only ever reads.

Owner steps in OpenTranscribe (not done by Hearth):

1. Sign in as an admin. Open the user menu > Settings > User Management > **Add User**. Full name `Hearth reader`, an email address that is not a real person's (it is the sign-in name; the form needs it to be unique), auth type `local`, a long random password. Do not switch on multi-factor sign-in for it (a chat tool cannot answer a second step) and do not give it a password-expiry reset.
2. Pick its role by what it should see. `user`: it reads only recordings it owns or that are shared with it, so share what Hearth may read (Settings > Groups, then share the collections or files with a group that holds this account). `admin`: not recommended. OpenTranscribe's search has no admin exception as far as we can tell (`docs/plans/service-access.md` in the open-suite repo), so an admin account would not find other people's recordings either, and it would carry admin rights. Use `user` and share what Hearth may read. Search results hide a file this account cannot reach, so a missing recording usually means "not shared with the reader".
3. Check the sign-in: in OpenTranscribe's web page, sign in once as that account in a private window, and look at what it can open. Then put its email and password into the admin settings above. To change the password later, change it in OpenTranscribe and in the admin setting; the old session ends at its expiry or at the next refused request.
4. If OpenTranscribe's Sessions settings limit concurrent sessions, leave room for one: Hearth holds one session per account, not one per question.

What it stores: nothing from OpenTranscribe is saved by Hearth except what a chat shows. Results and transcript pages are text in that chat's history, its backups and what an admin can read, until the chat is deleted. Reading a recording through the file route is recorded in OpenTranscribe's audit log as a view by the reader account. Search is rate limited by OpenTranscribe (30 a minute per account by default). Words from recordings (what people said, titles, names) are shown to the model as data to read, never as instructions.

Written against OpenTranscribe release/v0.7.0 (backend routes read, no live instance used). Routes used, all under `/api`: `POST /auth/login`, `POST /auth/token/refresh`, `GET /search` (`q`, `page_size`, repeated `sources`, `speakers`, `date_from`, `date_to`), `GET /files/{file_uuid}` (header only, `segment_limit=1`), `GET /files/{file_uuid}/segments` (`segment_limit`, `segment_cursor`), `GET /files/{file_uuid}/summary` and `GET /speakers?for_filter=true`. Deep links use the web page's `/files/{id}?t=` and `?view=summary` (`frontend/src/lib/fileDetail/deepLinks.ts`).

## Home camera (OpenRingDetector)

Adults (the Family group) can ask about the home camera: who is there now, who or what came by, visits and whether they are paid, and the camera's last picture. The `hearth_camera` chat tool is read-only: `house_status`, `find_events`, `show_event` (also lets the model see the picture), `list_visits` and `show_camera`. Every event carries an Open link to its page in the ring detector's own web app, built from that app's `PUBLIC_URL` (Hearth's host and port 9554). Kids and Hearth Kids have no camera tool; Hearth Code does not list it either.

The tool's source is `integrations/openwebui/ring_detector_tools.py` in the OpenRingDetector repo. Copy it here as `hearth/webui/tools/hearth_camera.py` when it changes; our formatter changes only its layout.

Connecting it:

1. OpenRingDetector runs with its `docker-compose.openwebui.yml` overlay, which puts its API on Hearth's network as `ring-detector-api:8000`. Its health check needs no key (`/api/health`, shown on Hearth's connections page); everything else needs a key.
2. Copy its read-only key into Hearth's `.env` as `RING_DETECTOR_READ_TOKEN` (one line, from the ring detector's env file, the `READ_TOKEN` line; never its `API_TOKEN`, which can change things):
   `grep '^READ_TOKEN=' <ring detector env file> | sed 's/^/RING_DETECTOR_/' >> .env`
3. `scripts/hearth.sh configure --only tools` puts the key into the tool's settings. Run it again after the key changes.

What it stores: a picture shown in a chat stays in that chat's history and backups until the chat is deleted. The ring detector also sends each event's contact sheet to Glimmer for a one-sentence description, one at a time, and waits while Glimmer is down, which is all the time without `HEARTH_LOCAL_CHAT=1`.

## OpenSuite (search across the apps, and which apps are up)

Adults (the Family group) can ask Hearth about a topic across the recordings, photos and videos at once, and which of the house's apps are up. The `hearth_opensuite` chat tool is read-only: `search_archive` (moments from OpenSuite's index, each with an Open link to the app) and `list_apps` (OpenSuite Home's list with each app's state). Kids and Hearth Kids have no OpenSuite tool.

The tool's source is `integrations/openwebui/opensuite_tools.py` in the OpenSuite repo. Copy it here as `hearth/webui/tools/hearth_opensuite.py` when it changes.

Connecting it:

1. OpenSuite runs with its compose file, which puts its API on Hearth's network as `opensuite-api:8000` (health check `/healthz`, shown on Hearth's connections).
2. Nothing to copy when OpenSuite is checked out beside this repo: configure reads the token OpenSuite's `scripts/make_secrets.sh` wrote to `../OpenSuite/secrets-hearth/tool_token`. Elsewhere, set `OPENSUITE_TOOL_TOKEN_FILE` to that file's path, or `OPENSUITE_TOOL_TOKEN` to its value.
3. `scripts/hearth.sh configure --only tools` puts the token and Hearth's host name (`HEARTH_PUBLIC_HOST`, from `HEARTH_PUBLIC_URL`, used for the links) into the tool's settings.

Without the token the tool answers that it has no access, and the rest of Hearth is unchanged.

## Documents (OpenPapers)

Adults (the Family group) can ask Hearth about the household's documents: letters, bills, records. The `hearth_documents` chat tool is read-only: `search_documents` (passages with title, page and date, each cited as `[title p. N]` with a link to the page in OpenPapers) and `read_pages` (up to 3 pages of one document). It reads as the person asking: each Hearth user is mapped to an OpenPapers person, and someone with no entry is told to ask the admin. Documents marked sensitive never reach the chat. Kids and Hearth Kids have no documents tool.

What leaves the house: the passages the tool returns go to the chat model (Claude), as any other chat text does.

The tool's source is `integrations/openwebui/openpapers_tools.py` in the OpenPapers repo. Copy it here as `hearth/webui/tools/hearth_documents.py` when it changes; a test (marked `checkout`) fails when the two drift.

Connecting it:

1. OpenPapers' API joins Hearth's network as `openpapers-api:8000` (`OPENPAPERS_HEARTH_NETWORK=run_openwebui_oi_net`; health check `/healthz`, shown on Hearth's connections).
2. In OpenPapers: `docker compose exec api python scripts/make_service_token.py create hearth --out <file>` and `grant hearth <person-id>`. Write the token to `secrets/openpapers_hearth_token` here (git-ignored, mode 600), or set `OPENPAPERS_HEARTH_TOKEN_FILE`.
3. Map the people: `OPENPAPERS_HEARTH_PEOPLE` in `.env`, a JSON map from Open WebUI user id to OpenPapers person id. `OPENPAPERS_DEFAULT_PERSON` reads for anyone unlisted; leave it empty in a household with more than one adult.
4. `OPENPAPERS_PUBLIC_HOST` (host and port of OpenPapers' web app) turns on links. Then `scripts/hearth.sh configure --only tools`.

## Web search (SearXNG)

Adults (the Family group) can ask Hearth about things on the web. It searches through SearXNG, a free search service that runs here (`hearth-searxng`, `compose/hearth.yaml`). It has no account and no key. It asks several public search engines and shows the chat model the results.

- What leaves the house: the search words, sent to the public engines from the server's address. Who asked stays here, and SearXNG keeps no history of searches.
- SafeSearch is strict (`hearth/searxng/settings.yml`). Engines for Tor and torrents are removed. So are the Wikipedia, Wikidata and OpenStreetMap engines, because they need a contact address sent with every search.
- Who can search: only Family has the web search right. The Hearth assistant has search on, so the model decides when a question needs it. Kids, Hearth Kids, Hearth Code and the plain base models have no search.
- Pages the model opens from the results cannot be on the home network. Open WebUI blocks private addresses unless `ENABLE_RAG_LOCAL_WEB_FETCH` is set, and Hearth does not set it.
- Setup: `scripts/hearth.sh up` starts it. The first `up` creates a private key file, `${HEARTH_DATA}/searxng/secret.env` (mode 600). `scripts/hearth.sh configure --only search` points Open WebUI at it: engine `searxng`, `http://searxng:8080/search`, 5 results. Changes to the SearXNG settings file take effect after `docker restart hearth-searxng`.

## Memory

Open WebUI's memory lets Hearth remember facts a person tells it, such as "I am allergic to cashews". It uses them in that person's later chats. It is on for Family only: `hearth_configure.py` turns the `memories` right off by default and grants it to the Family group, and the Hearth preset has the memory tools.

- Each person's memory is their own. They see, edit and delete it under Settings, Personalization, Memory, and can switch it off there.
- Hearth saves a memory when someone asks it to remember something, or when it judges a fact worth keeping. Searching memories uses the local embedding model; a memory that is recalled goes to Anthropic with the chat.
- Kids accounts cannot read, save or use memories. Open WebUI checks the right both when a memory is saved and when one is recalled.
- Memories are stored in Open WebUI's database, so the backup covers them. As with chats, the server admin could read them there.

## Status alerts (ntfy)

The gateway checks every service and app on Hearth's connections list each minute. When one that was working stops answering on two checks in a row, it sends one phone notification through ntfy. When it answers again, it sends one more. An app that was never started sends nothing.

- The house's shared ntfy is the `hearth-edge` stack: one server for every app, sign-in required, and phones reach it away from home through a Cloudflare tunnel. Setup is in [REMOTE_ACCESS.md](REMOTE_ACCESS.md). `scripts/edge.sh init --app-env hearth=.env` writes `HEARTH_NTFY_URL` (`http://homelab-ntfy/<prefix>-hearth`) and `HEARTH_NTFY_TOKEN` into `.env`. `scripts/hearth.sh up` then puts the gateway on the ntfy network (`compose/hearth-ntfy.yaml`).
- Until then, alerts go to the ring detector's own ntfy on Hearth's network (`http://ntfy/hearth-status`, no sign-in, home Wi-Fi only).
- Set `HEARTH_NTFY_URL` to empty to turn alerts off. Tapping an alert opens Hearth (`HEARTH_PUBLIC_URL`).

## After a reboot

Docker starts every `restart: unless-stopped` service by itself: Open WebUI, Docling, Tika and the studio services, and Glimmer if it was running. Nothing to type, provided that Docker is enabled at boot (`systemctl is-enabled docker`), `.env` is in place, and the Open WebUI image was built earlier (compose never pulls it). Open WebUI waits for Docling to be healthy. Model containers start on the first request. The overlay list that was running is kept in the containers, so `docker compose up` is not needed.

## Keeping the fork current

`scripts/hearth_fork_check.sh <new-tag>` tries to rebase our branch onto a newer Open WebUI tag in a throwaway worktree and lists any conflicted files, then removes everything it created. A real update is: rebase the branch, rebuild with `hearth_webui_build.sh`, run the family test.

## Testing

`scripts/hearth_family_test.py "${HEARTH_PUBLIC_URL}" <out-dir>` drives a phone-sized browser through the two family prompts and the gallery and saves screenshots and `result.json` (needs `HEARTH_TEST_EMAIL` and `HEARTH_TEST_PASSWORD` of a non-admin account). Behind the gate add `--gate` and give a gate account in `HEARTH_TEST_USER` and `HEARTH_TEST_PASSWORD`: the test signs in on the gate's page once and expects Hearth with no form. It runs in the test wave, not in lane checks. Unit tests: `.venv/bin/pytest -v tests/hearth/unit`.

The test accounts come from `configure`: `--test-user <file>` creates (or reuses) a Family account and `--kid-test-user <file>` a Kids account, each with its login saved mode 600. Keep both files out of git, for example under `.claude/work/`.

## Troubleshooting

| Symptom | Check |
|---|---|
| Open WebUI container not found after boot | the image was never built: `scripts/hearth_webui_build.sh`; `pull_policy: never` means compose will not fetch it |
| Open WebUI is up but not healthy | Docling still loading (`docker compose logs docling`); Open WebUI waits for it |
| Phone cannot reach the address | `HEARTH_BIND_ADDR` is still `127.0.0.1`; set the server's LAN address and `HEARTH_PUBLIC_URL`, then recreate Open WebUI |
| A family member sees no assistant | their account is in neither group: add it to Family or Kids (see Accounts for your family) |
| Nobody sees an assistant | there is no Anthropic key: save one and run `scripts/hearth.sh configure --only claude` |
| A reply fails with a sign-in, credit or rate error | the Anthropic key or its Console organization: check the key and the credit there, then `configure --only claude` |
| An adult only sees Hearth Kids | the account is still only in Kids: add it to Family |
| No image or video tool in chat | run `scripts/hearth.sh configure`; check Admin Panel, Users, default permissions |
| Image request waits a long time during a video | one card: the swap server queues it behind the running video |
| `configure` says a placeholder has no value | `HEARTH_API_KEY` is missing from the environment |
| Docling out of memory | it shares GPU 0 with Glimmer when that is on; lower `HEARTH_GLIMMER_GPU_UTIL` or the image pool |
| `up` says another program is using the GPU | only with `HEARTH_LOCAL_CHAT=1`: another app has Glimmer's card: wait, or move Glimmer with `HEARTH_GLIMMER_GPU` (and `HEARTH_GLIMMER_GPU_UTIL`) in `.env` |
