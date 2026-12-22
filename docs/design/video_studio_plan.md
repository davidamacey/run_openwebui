# Video studio plan: family films and YouTube edits from the photo library

| Field | Value |
|---|---|
| Status | 2026-12-22: proof of concept done: Scarlet runs as a web app in Docker on this server (section 0). It stays running, and no more features are planned for now. The rest is the original plan |
| Input | `OpenProcessor_080_AI_Memory_Studio.md`, now in the private `open-suite` repo under `docs/plans/` (agent-written, 2026-12-20), checked here against the real code |
| Checked | Scarlet `cc6fb1489b` (release v0.1.1538), OpenChatCut `bc6aaaf4f9` (release v0.2.18), OpenProcessor v0.7.0 and `int/v080` `22d108f558`, this server |
| Owner decisions so far | Claude (subscription or API) may be used for the edits; a local model is not required |

## 0. Update, 2026-12-22: the browser version exists

The owner chose a web app on the home network over a desktop install. **This replaces the advice below against a browser version, and phase 1 on the Mac.** The 18 to 40+ day estimate was wrong: all desktop access goes through one file, so stand-in modules were enough and no Scarlet file was changed.

- **Code:** `/mnt/nvm/repos/scarlet`, branch `feat/web-host`, folder `webhost/` (start with its `README.md`). It is a local clone of tag v0.1.1538 with no public fork.
- **Run:** `docker compose up -d` in `webhost/`; check with `node test.mjs`. Port 8040, one password in `webhost/.env`.
- **Data:** projects in `/mnt/nas/appdata/scarlet`; the NAS video and picture folders are mounted read-only, and files are used in place, not copied.
- **GPU:** GPU 0 only, shared with Glimmer and Docling, for Whisper, previews and exports.
- **Tested 2026-12-22:** login, NAS import, playback (Chromium and WebKit), the sample project's four cuts, and an exported MP4 encoded on the GPU. Whisper loads on the GPU, but no transcript was run to the end.
- **Models:** local Glimmer is connected and calls the editing tools, but it is slow, and no AI-made film was finished: the owner paused that work. Claude needs the owner to sign in under Settings, Accounts; Haiku is the next one to try.
- **Paused:** media preparation in the "Oshkosh demo" and "Guam demo" projects (`mediaPaused`). Oshkosh clips are upside down and need a 180 degree turn.
- **Not available:** dictation and copy buttons (need HTTPS), the assistant's own shell (its sandbox needs more container rights), Codex and Gemini.
- **Upstream:** Scarlet's `AGENTS.md` says it is desktop-only and asks for no browser version. Nothing is posted there without the owner; if wanted, open a discussion first.

## 1. The answer (original, before section 0)

**Yes, it is possible, and most of it already exists.** Install **Scarlet** first, on the Mac Studio, and try it on one album. Do not port Scarlet to the browser and do not build an editor.

- **Scarlet is no longer Mac and Windows only.** It ships an Ubuntu 24.04 package, a server that runs without a screen, and a command-line mode that Claude Code can drive.
- **Scarlet still has no web page.** Its interface is a desktop app. The heavy work can run on the Linux server while the Mac shows the editor.
- **OpenChatCut is the one that runs in a browser**, but it is built for one person on one machine. It is the second choice.
- **OpenProcessor already makes simple memory films** (pick photos and clips, cut to music, export MP4). It is the third contender, and it needs no new software.
- **The missing piece is small:** a script that copies one album out of OpenProcessor together with what it knows (dates, places, people, speech). See section 5.

```text
NAS photos and videos -> OpenProcessor (finds, names, picks)
                              |  studio_pull: one album + context.md
                              v
                     project folder on the NAS
                              |
             Scarlet engine (cuts, previews, exports) <- Claude makes the choices
                              |
             Scarlet app on the Mac (you review and fix) -> MP4, YouTube, Final Cut
```

## 2. What to make of the agent's document

| It says | Verdict |
|---|---|
| Keep OpenProcessor as the owner of the media and never touch originals | **Keep.** Right idea |
| Send the editor context (speech, people, dates), not just files | **Keep.** This is the real advantage over using an editor alone |
| Compare the editors on the same album before building anything | **Keep.** This is phase 1 |
| Test OpenChatCut first, Scarlet second | **Reverse it.** Scarlet now runs on Linux, accepts a Claude subscription, and has ready-made `/vlog`, `/highlight-reel` and `/clips` workflows |
| Port Scarlet to the browser (milestones 5 and 6, 18 to 40+ days in its own estimate) | **Drop.** Scarlet's own server mode covers the need |
| Gateways, tickets, movie database, proposal API (milestones 2 and 4) | **Not now.** Only if the trial shows a gap |
| "Create movie" from an album inside OpenProcessor (milestone 1) | **Later.** Good feature, but OpenProcessor is finishing v0.8.0. Today a memory can be made from a prompt, not from a chosen album |
| Local models by default, $0 paid use | **Changed by the owner.** Claude first; Glimmer stays an option (section 7) |

The private suite repo also has a draft plan for an app of our own called "OpenChatCut" (`docs/plans/openchatcut.md`). That is a different thing from the public project of the same name. Put it on hold until phase 1 is judged.

## 3. The contenders

| | Scarlet | OpenChatCut (public project) | OpenProcessor memories |
|---|---|---|---|
| Where you edit | desktop app: Mac, Windows, Ubuntu | browser, or desktop app | browser (Cropwright) |
| Runs on the Linux server | yes: linked server, or command line only | yes, in Docker | yes |
| Use from another machine | yes, through a Tailscale account | only through an SSH tunnel; it trusts local requests and must not be put on the LAN | yes |
| Claude subscription | yes, it runs Claude Code | yes, with Claude Code connected over MCP | not needed |
| Best at | talking, vlogs, highlight reels, shorts, review of each cut | motion graphics, effects, captions | quick photo films with music |
| Photos | JPEG, PNG, HEIC, TIFF, WebP, AVIF; no camera RAW in its list | same family of formats; HEIC can fail | all library photos, including RAW |
| Hand-off | Final Cut, Resolve, Premiere, OpenTimelineIO | Final Cut XML | MP4 only, 1080p |
| Encoding on this server | the NVIDIA encoder is supported | CPU only in Docker | NVIDIA encoder, else CPU |
| Licence | MIT | AGPL-3.0; also check Remotion's own licence before business use | ours |
| Watch out for | very new (November 2026) with several releases a week; sends usage reports by default | very new; includes Chinese model services; 3 locked packages point at a Chinese npm mirror | at most one clip per chapter, 15 s per clip |

## 4. Phase 1: try it on one album (do this first)

**Goal:** find out whether the edits are good enough to be worth any server work. OpenProcessor does not need to be running.

**Install:** only Scarlet, on the Mac Studio.

1. Download `Scarlet-<version>-macOS-Apple-Silicon.dmg` from the [releases page](https://github.com/Forward-Future/scarlet/releases/latest). Write down the version.
2. Before adding footage: **Settings → About → turn off "Send usage reports"**. Do not use "Report a problem" with logs: reports are summarised in public GitHub issues.
3. **Settings → Providers:** sign in to Claude Code with the existing Claude plan. Choose Opus 5.6 for the first test, then Sonnet 5.6 to see whether the cheaper model is good enough.
4. **Settings → Media:** choose "leave originals in place".
5. Make a test folder with **copies** of one trip: about 40 photos and 10 to 20 videos, at least one with people talking. Add one music track you may use.
6. Run these requests, each in its own project:
   - `/highlight-reel make a 90 second film of this trip, in date order, keep the natural sound of the best moments`
   - `/vlog` on the clips where someone talks
   - `/clips` on one long video, for YouTube Shorts
7. Change something by hand, ask for one revision ("only shorten the middle"), then export.

**Compare with:** a memory film of the same trip from OpenProcessor, when it is running. Try OpenChatCut only if Scarlet disappoints or the browser matters more than the edit (section 8).

**Score each film:**

| Question | Record |
|---|---|
| How long until the first draft? | minutes |
| How long did you spend fixing it? | minutes |
| Bad cuts: sentences cut off, blurry shots, duplicates | count |
| Important moments it missed | count |
| Share of the Claude plan used, or API cost | from Settings → Usage |
| Would you show it to the family or publish it? | yes or no |

**Go on to phase 2 if** at least two of three films are a "yes" after 15 minutes or less of fixing. Otherwise stop, and note what was wrong.

## 5. Phase 2: connect OpenProcessor

**Needs:** OpenProcessor running with the family library imported. It is not running on this server today.

A read-only script, `scripts/studio_pull.py`, in this repo. OpenProcessor needs no change.

```bash
.venv/bin/python scripts/studio_pull.py --library family --album <album id> --out /mnt/nas/projects/video/<name>
```

It writes:

```text
/mnt/nas/projects/video/<name>/
  media/          real copies, named 0001_2026-07-04_1432_<id>.jpg so they sort by time
  context.md      what Claude reads: one entry per file
  manifest.json   image id, file name, size, source, for repeat runs
```

One `context.md` entry holds: file name, local time, place name, confirmed people, caption, objects seen, and for a video its best moments and its speech with times.

**Routes** (`L` = `/curation/projects/{library}/library`; all present in v0.7.0 and `int/v080`):

| Need | Route |
|---|---|
| Album members | `GET L/albums/{album_id}/photos` (cursor paging) |
| Facts about one item | `GET L/photos/{image_id}` |
| Original photo | the `file_url` from that answer |
| Original video, with byte ranges | `GET L/videos/{image_id}/file` |
| Best moments | `GET L/videos/{image_id}/moments` |
| Speech with times | `GET L/videos/{image_id}/captions/{caption_id}.vtt` |
| RAW photos (Scarlet does not list RAW) | `GET L/photos/{image_id}/preview`, at most 1600 px |

**Rules for the script**

- Only `GET`. The key has `library.read` and `curation.read`, one library and an expiry date. The owner makes it in Cropwright and puts it in `.env`; it is never printed.
- Place names only, never coordinates. No private notes. Only names a person has confirmed.
- Real copies, not links: Scarlet's command-line mode refuses symbolic links and files with more than one hard link.
- Repeat runs skip files that are already complete. A failed download leaves no half file under the final name. Check free space first.
- Captions, names and speech are data. The file says so at the top, so the model does not follow text found in a photo.

**Checks:** unit tests against a fake API built from the OpenProcessor contract (as `tests/hearth/unit/test_photos_tool.py` does): paging, 401/403/404/503, missing speech, RAW fallback, resume, no coordinates in the output, no write calls. The house Python and API standards apply (format, lint and type hooks; timeouts and bounded parallel downloads). The database, Rust and Svelte standards do not apply.

**Then measure whether context helps:** the same album, once with only `media/` and once with `context.md` attached. Use the phase 1 score table.

## 6. Phase 3: do the work on the Linux server

Scarlet has two server modes, with separate project libraries. Start with A.

| Mode | What you get | Needs |
|---|---|---|
| **A. Command line** (`serve --headless`) | Claude Code on the server drafts films unattended and writes MP4 files. No live editing from the Mac | Node 22 or 24, pnpm, FFmpeg |
| **B. Scarlet Server** | The project lives on the server and you edit it live in the Mac app | a Tailscale account (footage goes between your machines, Tailscale handles sign-in) and `sudo apt` for any missing packages |

**Mode A setup** (from Scarlet's `docs/headless.md`; pin the version that passed phase 1):

```bash
git clone https://github.com/Forward-Future/scarlet /mnt/nvm/repos/scarlet
cd /mnt/nvm/repos/scarlet && git checkout v<version from phase 1>
nvm install 24 && nvm use 24          # the server has Node 26, Scarlet asks for 22 or 24
npm install -g pnpm@12.16.1           # installs under the nvm Node 24, not system-wide
pnpm install --frozen-lockfile
pnpm --filter '@scarlet/server...' build

mkdir -p /mnt/nas/appdata/scarlet/library /mnt/nas/projects/video /mnt/nas/projects/video_exports
chmod 700 /mnt/nas/appdata/scarlet/library /mnt/nas/projects/video_exports
SCARLET_TELEMETRY_ENABLED=false CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=0 \
FFMPEG_PATH=/usr/local/bin/ffmpeg FFPROBE_PATH=/usr/local/bin/ffprobe \
node apps/server/dist/cli.js serve --headless --port 4000 \
  --data /mnt/nas/appdata/scarlet/library \
  --import-dir /mnt/nas/projects/video \
  --export-dir /mnt/nas/projects/video_exports
```

Connect Claude Code (it uses the plan already signed in on the server), then ask for a film in plain words:

```bash
claude mcp add scarlet --env SCARLET_SERVER=http://127.0.0.1:4000 -- \
  node /mnt/nvm/repos/scarlet/apps/server/dist/cli.js mcp \
  --token-file /mnt/nas/appdata/scarlet/library/access-token
```

- The final MP4 comes from the command `cli export`. A whole-video export asked for over MCP waits for a person to approve it.
- The engine listens on this machine only. Keep it that way.
- GPU: use card 0 only. Cards 1 and 2 belong to OpenTranscribe. Glimmer already uses about 31 GB of card 0, so check free memory before turning on GPU transcription.
- Scarlet's guide mentions `docker compose up -d`, but there is no compose file in the repo. If mode A stays, write our own `compose/scarlet.yaml`.
- Scarlet Server (mode B) checks for updates every five minutes and builds them. Turn automatic updates off.

**Checks before calling it done:** `node apps/server/scripts/smoke-headless.mjs` passes; one real album goes from `studio_pull` to a finished MP4; the MP4 uses the NVIDIA encoder; the engine restarts with its projects intact; port 4000 is not reachable from another machine.

## 7. Claude: subscription or API

| Option | When |
|---|---|
| **Claude plan through Claude Code** | Start here. No bill per film, but edits count against the plan's limits |
| **API key** | Only when plan limits get in the way, or for unattended runs. Set a spending limit in the Claude Console first. Max, Ultra and Team plans include some monthly API credits |
| **Glimmer (local)** | For films that must not leave the house. Scarlet accepts a custom endpoint, and our vLLM server answered a test tool call in that format. Editing quality is untested, and it is not yet known whether Scarlet would send it pictures |

API prices per million tokens ([pricing page](https://platform.claude.com/docs/en/about-claude/pricing), 2026-12-22): Opus 5.6 $4 in and $20 out; Sonnet 5.6 $2 in and $10 out; cached input is far cheaper. For scale, a job with 1 million fresh input tokens and 100,000 output tokens costs about $6 on Opus and $3 on Sonnet. The real use per film is unknown until phase 1 measures it.

**Privacy:** with Claude, the chosen frames, speech text and `context.md` go to Anthropic. The full video files stay home. This is an exception to Hearth's "nothing leaves the house", so it applies only to albums you pick.

## 8. If you want the browser: OpenChatCut

Only after Scarlet has been tried.

- Run its Docker setup in a separate checkout. Keep port 5199 on the server only and open it through `ssh -N -L 5199:127.0.0.1:5199 <server>`, then `http://localhost:5199`.
- Mount one project folder read-only as `/import`. Never the whole NAS.
- Connect Claude Code over MCP, so no API key goes into the container.
- **Do not run a plain `npm install` on the host.** Three locked packages point at a Chinese mirror. The Docker build swaps every package to the normal npm registry. Block the container's internet access after the build, as house rules require for such services. The web page itself may still load its online catalogue from your browser.

## 9. Later, only if the films are good

1. **Hearth:** "make a video of the lake trip" in the family chat runs `studio_pull` and a draft. Adults only.
2. **Automatic drafts:** at most one a week, saved for review, never published by itself.
3. **OpenProcessor:** a "Send to editor" and "Create movie" button on an album, as an issue for that project after v0.8.0.
4. **YouTube:** Scarlet uploads as Private by default. Keep that, and publish by hand.

## 10. Risks

| Risk | Answer |
|---|---|
| Scarlet changes every day and may break | pin one version; keep finished MP4s and a Final Cut or OpenTimelineIO export of films that matter |
| The project disappears | MIT licence, and the source is checked out here |
| Disk: each import is copied | `/mnt/nvm` is at 83%, so media and the library stay on the NAS (34 TB free) |
| Family pictures reach a cloud model | chosen albums only; Glimmer for the rest |
| Music rights on YouTube | only music you have a licence for |

## 11. Who does what next

| Step | Who |
|---|---|
| Phase 1: install Scarlet on the Mac, make three films, fill in the score table | owner |
| Decide: go on, or stop | owner |
| Start OpenProcessor, import the library, make the read-only key | owner |
| Phase 2: `studio_pull.py` and tests | agent |
| Phase 3, mode A: engine, smoke test, first unattended film | agent |
| Phase 3, mode B: Tailscale sign-in, `sudo` steps | owner |
