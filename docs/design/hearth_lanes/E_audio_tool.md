# Lane E: OpenAudio as a chat tool

Goal: a family member in Hearth chat says "clean the noise out of this recording" and gets the cleaned audio back as a file in the
chat and in Library > Media. OpenAudio (a separate repo and container) does the audio work; Hearth only calls its HTTP API.

## Facts (read, do not guess)

- OpenAudio runs as container alias `openaudio-api`, port 8080, on Docker network `run_openwebui_oi_net`. No token (network only).
  From the host it is `http://localhost:5474`. Max upload 2048 MB, max audio 4 hours.
- Real API description, saved from the running service (read these files, they are git-ignored scratch):
  `/mnt/nvm/repos/run_openwebui/.claude/tmp/openaudio_api/{status,operations,openapi}.json`.
- Endpoints: `GET /v1/status` (same shape as OpenSpeakers: models, state, capabilities, pools), `GET /v1/operations`,
  `POST /v1/jobs` (multipart `file`, or JSON `source_url` / `recording_id`; fields `operation` = clean | separate | diarize |
  transcribe | tag | emotion | label | export, `params` JSON, `wait_s` up to 120), `GET /v1/jobs/{id}`, `GET /v1/outputs/{id}`.
- Cleaning a 5 minute clip takes about 40 s on CPU: submit, then poll `GET /v1/jobs/{id}` (do not rely on `wait_s`).
- Documented pattern to follow, not reinvent: Open WebUI Python tools (Valves, `__files__`, `__user__`, `__request__`,
  `__event_emitter__`); the existing `hearth/webui/tools/hearth_switchboard.py` already saves generated audio as a file with
  `upload_image` and meta `kind: 'audio'`; copy that pattern for the result file.

## Work

1. Registry (`hearth/registry.yaml` + `hearth/registry.schema.json`): add a kind `audio-processing` (the schema must accept it
   and its capability words: denoise, speech-enhancement, diarization, speech-detection, silence-trim, split-at-pauses,
   speaker-embeddings, overlap-detection; look at `status.json` for the others). One entry `openaudio` with `route: static`,
   `status_url: http://openaudio-api:8080/v1/status`, licence from the openapi/status text, placement in all three profiles as
   "no GPU of ours" (OpenAudio manages its own GPU). `hearth_render.py` and the gateway status aggregation must list it in the
   feed (kind `audio-processing`) and in `docs/hearth_models.md` (regenerate with `python scripts/hearth_render.py --docs`).
2. Tool: extend `hearth/webui/tools/hearth_switchboard.py` (and its `.valves.json`) with `clean_audio(file)`,
   `separate_sound(file, what)`, `who_spoke_when(file)` and `transcribe_audio(file)`: each reads the user's attached audio
   from `__files__`, submits to OpenAudio, polls with a bounded timeout and bounded sleep, and returns a short text answer plus,
   for clean and separate, the result saved as a gallery audio file. Valve `audio_url` default `http://openaudio-api:8080`.
   Errors become a plain-language sentence (service down, file too large, job failed), never a traceback.
3. Preset text: add one short paragraph to `hearth/webui/models/hearth.json` system prompt (keep it under 250 words in total, a
   test enforces that) saying when to use these tools. Do not change anything else in the preset.
4. Tests (`tests/hearth/unit/`): red first, then green. Use a loopback fake server like the existing switchboard tests (not
   `aioresponses`, see Lane D notes). Cover: submit then poll then result saved; job failure; timeout; service unreachable;
   file too large; registry and schema accept the new kind; models table matches the render.
5. Docs: add a section to `docs/hearth_chat_tools.md` and update `docs/HEARTH_SERVING.md` where speech is described. No LAN
   IP or personal email anywhere (a pre-commit hook enforces it); use container names.

## Rules (from the repo and the owner)

- Work only in this worktree (`.claude/worktrees/audio`, branch `hearth/audio`), commit in small conventional commits
  (`feat(hearth): ...`), hooks on, never `--no-verify`, never push, merge, stash or touch another checkout.
- Light checks only: `.venv` tests of the touched files (`/mnt/nvm/repos/run_openwebui/.venv/bin/pytest tests/hearth/unit -q`),
  ruff via the hooks. No docker, no compose, no GPU, no network calls to running services.
- Run the whole unit suite before the last commit (it must stay green: 137+ tests).
- Finish by listing what you changed, test counts, and anything you could not verify. The coordinator runs the live wave.
