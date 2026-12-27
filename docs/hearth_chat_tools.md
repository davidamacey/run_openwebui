# Hearth chat tools and presets

Open WebUI v0.14.3 already ships `generate_image` and `generate_video` as built-in tools (`backend/open_webui/tools/builtin.py`). They are offered
when the model has the capability, the built-in category is on, the feature is on in the chat and the user has the permission
(`utils/tools.py`). So Hearth writes no generation tool of its own. It turns those on by default in a model preset, adds three small workspace
tools (status, on/off and speech; conversations; recordings; photos; transcripts), and writes the system prompts. Sources read: Open WebUI docs `reference/plugins/tools.mdx`,
`events-and-ui.mdx` and `reference/api/tools-and-runs.md`, and the v0.14.3 source.

## The switchboard tool (`hearth/webui/tools/hearth_switchboard.py`, id `hearth_switchboard`)

Public async methods become tool schemas from their docstrings. Valves: `gateway_url`, `api_key`, `timeout_s`, `speech_url`, `default_voice`,
`speech_timeout_s` (defaults in `hearth_switchboard.valves.json`; the key is `${HEARTH_API_KEY}`, filled in by the configure script, never echoed).

| Method | What it does |
|---|---|
| `list_creative_models()` | One line per image, video and speech model from `GET /v1/hearth/status`: ready, loading, off or unavailable (with the reason), GPU. |
| `turn_on_model(model)` | Resolves an id, a name, or the words `image`, `video`, `speech`; `POST /v1/hearth/models/<id>/load`; status line with the expected load time. |
| `turn_off_model(model)` | Same resolution; `POST .../unload`; on 409 says a video is still being made. |
| `list_models(kind)` | Every model (kinds chat, image, video, speech, transcription, audio-processing, document) of every kind with state, capability pills (`capabilities`), `summary` and `best_for` from the status feed, so the chat model can advise which one fits a task. |
| `list_voices()` | The voices the speech service offers now (`GET <speech_url>/v1/audio/voices`), by name; saved (cloned) voices first and marked from `GET /api/voices`. |
| `clone_voice(name, file_id, transcript, model, confirmed_own_voice)` | Turns a recording uploaded in the chat into a named voice (`POST <speech_url>/api/voices`, multipart `name`, `model_id`, `reference_audio`, `reference_text`). Refuses until the user confirmed the voice is their own or permitted. Only files the user uploaded in this chat are read. |
| `generate_speech(text, voice, model)` | A saved voice is found by name (any capitals) or id in `GET /api/voices` and, with no `model` given, spoken by a model with `voice-cloning`. Checks `model` (optional) against the feed's speech models, calls `POST <speech_url>/v1/audio/speech`, then saves the audio as a real file through Open WebUI's own upload (`routers/images.py upload_image`, the handler images and videos use) with metadata `kind: audio`, `model`, `prompt` (the text), `voice` and `seconds` (when the service sends `X-Audio-Seconds`), linked to the chat message when `chat_id` and `message_id` are known (from `__chat_id__`, `__message_id__` or `__metadata__`; temporary and channel chats are not linked). The saved file is added to the reply's message (event `chat:message:files`, type `audio`), where our Open WebUI plays it with native controls; it also appears in the gallery and can be downloaded. The tool returns no HTML embed: an embed is sandboxed and sends no sign-in cookie, so the file route refused it with 401. `generate_conversation` and the recordings tool show their audio the same way. An unknown name answers with the list of speech models and their state. |

Errors come back as one sentence for the family, never a traceback. No model name is hardcoded: everything comes from the status feed
(`kind`, `available`, `reason`, `state`). A voice model that OpenSpeakers reports but that has no placement in the current profile
(`hearth/registry.yaml`) is listed as unavailable with that reason. Speech to text (`whisper-1`) is not part of OpenSpeakers' model status
list, so it counts as ready while the OpenSpeakers health check answers. The tool uses aiohttp, so the Tool Sandbox must stay off (tools.mdx, "Writing tools for the Tool Sandbox").

## The conversation tool (`hearth/webui/tools/hearth_conversation.py`, id `hearth_conversation`)

One method, `generate_conversation(turns, voices, model)`: a back-and-forth between up to 4 speakers becomes one mp3, saved and played like
generated speech (metadata `kind: audio`, `model`, `prompt` (the transcript), `voice` (speaker to voice), `seconds`, chat and message ids), so
it also appears in Library > Media. `turns` is `[{"speaker": "Anna", "text": "..."}]` (at most 500 turns and 20000 characters); `voices` is an
optional map such as `{"Anna": "Grandma", "Ben": "Adam"}`. Speaker names and voice names match in any capitals. Valves: `gateway_url`,
`api_key`, `timeout_s`, `speech_url`, `conversation_timeout_s` (900), `conversation_poll_s` (2).

It is its own tool to keep each tool file within the repo's size limit; Open WebUI loads a tool from one source text, so the few shared
helpers are copies, and a test keeps them identical.

1. Saved voices come from `GET /api/voices`, preset voices per model from `GET /api/voices/builtin/{model_id}`. With no `model` the tool takes
   the first usable speech model of the status feed (loaded ones first) that can voice everyone; a saved voice needs a model with
   `voice-cloning` (for example F5-TTS), preset voices work with their own model (for example Kokoro). A speaker without a voice gets a
   different preset voice; a model with no presets asks for a saved voice. Saved and preset voices mix only on a model that has both.
2. `POST /api/tts/script` (`model_id`, `speakers[].voice_id`, `turns[].speaker` as an index, `output_format: mp3`) answers 202 with a `job_id`.
3. The tool polls `GET /api/tts/jobs/{job_id}` until `complete`, `failed` or `cancelled`. After `conversation_timeout_s` it cancels the job
   (`DELETE`) and says so.
4. `GET /api/tts/jobs/{job_id}/audio` is read with a 100 MB limit and stored through Open WebUI's own upload.

Errors are one sentence each: bad script (checked before any call), unknown voice (with the voices that exist), the service's reason for a 400
or 409, service down, job failed or cancelled, file gone or too large, save failure.

## The recordings tool (`hearth/webui/tools/hearth_recordings.py`, id `hearth_recordings`)

| Method | What it does |
|---|---|
| `clean_audio(file)` | Takes the recording attached to the chat (by file name, or the only attached file), sends it to OpenAudio and returns the noise-cleaned audio. |
| `separate_sound(what, file)` | Pulls the described sound (for example "car horn") out of the recording; saves the isolated sound and the rest of the recording as audio files. |
| `who_spoke_when(file)` | Finds the speakers and when each one speaks; answers in text, with the words when a transcript exists. |
| `transcribe_audio(file, language)` | Writes down every spoken line with its time and speaker; answers in text. `language` is optional (detected when empty). |

Valves: `audio_url`, `audio_timeout_s`, `audio_poll_s`, `audio_max_mb` (`hearth_recordings.valves.json`). The tool holds no API key. The few
helpers it shares with the switchboard are copies, and a test keeps them identical.

OpenAudio is a separate service (its own repo and container, alias `openaudio-api`, port 8080 on the `oi_net` network, no token). Hearth only calls its HTTP API (`audio_url` valve, default `http://openaudio-api:8080`); OpenAudio chooses and loads its own models and GPU.

1. The tool reads the user's attached recording from `__files__` (a file name or id picks one when several are attached; only files this user uploaded in this chat are read). A recording over `audio_max_mb` (default 200 MB) is refused with a sentence before it is read into memory; OpenAudio itself takes up to 2 GB and 4 hours.
2. `POST /v1/jobs` (multipart `file`, `operation` = `clean`, `separate`, `diarize` or `transcribe`, `params` as JSON: `{"prompt": "<what>"}` for separate, `{"language": "<code>"}` for transcribe). It answers 202 with a `job_id`.
3. The tool polls `GET /v1/jobs/<job_id>` every `audio_poll_s` seconds (default 2) until the status is `succeeded`, `failed` or `cancelled`, and gives up after `audio_timeout_s` (default 600 seconds, upload to result). It does not rely on `wait_s`: cleaning a 5 minute clip takes about 40 seconds on CPU. The chat shows the job progress in its status line.
4. For clean and separate, each `audio` output is downloaded (`GET /v1/outputs/<id>`) and saved through Open WebUI's own upload, exactly like generated speech (metadata `kind: audio`, `model: openaudio`, `operation`, `prompt`, chat and message ids), so it plays in the chat and appears in Library > Media. Separate saves the isolated sound and the rest.
5. For transcribe, the job itself carries no text: its summary ends in the first 200 characters of the words, which the tool removes, and the full transcript is read from `GET /api/v1/recordings/<recording.id>/transcript?limit=200`, following `next_cursor`. Every segment is shown as `[m:ss] Speaker N: text`, speakers numbered in order of appearance. At 6000 characters the answer is cut at a whole line and says so. The recording id must be a UUID; at most 10 pages of 4 MB each are read, and reading stops once there is more than can be shown.
6. For diarize (who spoke when) the same transcript is shown when the recording has one with speakers. Otherwise, and for any job without a recording, the answer is the job summary plus the first text report (txt, srt, vtt, json, csv, tsv or rttm), cut to 6000 characters. The status line only says that the answer is ready.
7. Every failure is one sentence: service down, too large (413), unreadable file (400 or 422), service not ready (503), job failed (with its reason), cancelled, result file gone, or no longer waiting (timeout).

The Hearth API key is never sent to OpenAudio. Open WebUI's Tool Sandbox must stay off (the tool uses aiohttp).

## The music and sounds tool (`hearth/webui/tools/hearth_sounds.py`, id `hearth_sounds`)

Family only. Open WebUI has no music or sound generation of its own (v0.14.3 has `generate_image` and `generate_video`; its audio settings are
speech only), so this tool calls OpenSoundRoom through the gateway (`/v1/sound`). Setup: `HEARTH.md`, "Music and sound effects".

| Method | What it does |
|---|---|
| `make_music(prompt, seconds, bpm, key, instrumental, lyrics, count, seed, format, model, mode)` | A tune, a song or background music; 1 to 4 versions, FLAC or WAV. |
| `make_sound_effect(prompt, seconds, count, seed, format, model, mode)` | A sound effect or ambience. |
| `media_job(job_id, app)` | "Is it ready?": the state of a job, or the finished sound saved and played here. `app` is `opensoundroom`. |

1. Lengths, tempo, counts and the other options are checked against what `GET /v1/sound/operations` says the chosen model takes. The tool names no model and no range.
2. `mode` is `now` (wait for it) or `queue` (give the job link at once). `draft` (prepare it for approval) answers that it is not available yet.
3. The tool submits a job, shows the job's link, and waits at most 45 seconds. A job that is not finished keeps running and can be asked about later.
4. A finished file is saved through Open WebUI's own upload, so it is in Library > Media, named `generated-music-…` or `generated-effect-…`. Its metadata holds `media_output`: the suite's `opensuite.media-output/1` record (checksum, model, revision, licence with `home_use_only`, prompt, seed, what was asked, measured length, loudness and peak, job link).
5. The file is kept exactly as OpenSoundRoom made it. OpenSoundRoom brings each sound to one level (-14 LUFS by default, peak at or below -1 dBTP).
6. It is sent with Open WebUI's `files` event (`type: audio`), and the model is told to end its reply with `<div><audio controls>/api/v1/files/<id>/content</audio></div>` and a download link (without the `<div>` Markdown shows the line as text). An HTML embed is not used: its sandboxed frame sends no sign-in cookie, so the file is refused. If the model leaves the lines out, the file is still in Library > Media.

Valves, named after the planned Music & Sounds settings page: `sound_url` (the gateway's `/v1/sound`; OpenSoundRoom's own `/v1` works too),
`sound_key`, `default_music_model`, `default_effect_model`, `default_music_seconds` (60), `default_effect_seconds` (5), `loudness_lufs`
(sent only to a service that takes a level per job; OpenSoundRoom does not yet), `music_prompt_template`, `effect_prompt_template`
(`{{prompt}}` is what was asked), `inline_wait_seconds` (45 at most); also `web_url`, `poll_s`, `timeout_s`, `max_mb`. `configure` fills
`sound_url`, `sound_key` and `web_url` on every run. OpenSoundRoom's token stays in the gateway.

## The presets (`hearth/webui/models/`)

`hearth` (default, readable by the Family group) sits on `claude-haiku-5-5` (see `HEARTH.md`, "The chat model") with native function calling, `reasoning_effort: low`, default features
`image_generation` and `video_generation`, its chat tools, and four suggestion prompts. Its system prompt:

> You are Hearth, the helpful assistant for a family. Keep answers friendly and short.
>
> Pictures: for a picture, drawing or painting, call generate_image with a rich English prompt (subject, style, light) of your own; never ask about settings. Size 1024x1024, landscape 1344x768, portrait 768x1344.
>
> Videos: for a video, clip or animation, call generate_video, seconds 5 unless another length is asked (10 at most), size 960x544 (544x960 portrait). If it says video needs the second GPU, pass that on.
>
> Speech: to read aloud, call generate_speech (with a voice if named); for a dialogue, generate_conversation.
>
> Music and sounds: make_music for a tune or song, make_sound_effect for an effect, media_job to check one. Copy each <audio> and Download line a tool gives, unchanged, at the end of your reply.
>
> For an attached recording, clean_audio (noise), separate_sound (one sound), who_spoke_when or transcribe_audio (words).
>
> Our photos, people, trips or projects: the photo tools; answer only from them.
>
> Recordings: use the transcript tools, share links.
>
> Several apps at once, or which apps are up: the OpenSuite tool.
>
> Our documents: search_documents; answer from its passages, cite [title p. N].
>
> A first result after a pause is slower: say so once, then describe it in a sentence.
>
> Use list_models, list_voices, turn_on_model and turn_off_model only when asked what can be made, which model, voice or transcription model fits, or to switch one; go by best_for. Before clone_voice, ask neutrally whether it is their own voice or the speaker agreed. Never call the video tool for a picture or plain chat.
>
> Editing an uploaded photo is not available; say so. You see uploaded photos and documents.

`hearth-code` (Family) has no image or video defaults, `reasoning_effort: medium`:

> You are Hearth Code, a careful coding helper. Explain the idea first in a few sentences, then show the code. Ask for the exact error text and the code involved before guessing. Never invent library functions or APIs: if you are not sure something exists, say so and suggest how to check the documentation. Keep examples small and runnable.

`hearth-kids` ("Hearth Kids", readable by Family and Kids) is the children's assistant: image and video generation on, no tools, no web search, no
code interpreter, and every other built-in tool category switched off (a category that `meta.builtinTools` does not name is on). Its child-safety
system prompt is in `hearth/webui/models/hearth-kids.json`. The hidden base `claude-haiku-5-5` must be readable by both groups for the presets to
work, so a child can open it by address; it therefore has its own short child-safety prompt and no generation tools. The presets do not inherit it.

The tools are granted to the Family group only. Open WebUI's model and tool update routes ignore `access_grants`, so the configure script
sets access through `model/access/update` and `tools/id/{id}/access/update`.

The local model's base row, `muse-glimmer-gptq`, carries the same prompt. OpenCode on the host talks to the Glimmer server directly (contract section 7), not through these presets.

## The photos tool (`hearth/webui/tools/hearth_photos.py`, id `hearth_photos`)

Read-only, Family only (never on Hearth Kids). `find_photos(query, limit)`, `similar_photos(photo)`, `describe_photo(photo)`, `list_people(name)`,
`find_collections(query, kind, limit)`, `project_overview(project)` and `find_in_project(project, text, limit)`; `photo` is an image id or `[n]` of the
last search in the same chat (kept in memory per user and chat: 256 chats, 4 hours). Search first asks OpenProcessor to read the sentence
(`library/search/understand`), then searches with the words and filters it returns. Admin settings: `photos_url`, `cropwright_url`, `default_key`,
`default_library`, `timeout_s`, `max_results` (24 at most), `thumb_px`; per person: `openprocessor_key`, `library`. Details and the routes used are in
`docs/HEARTH.md`, "Photos and projects (OpenProcessor)". Tests: `tests/hearth/unit/test_photos_tool.py` (fake OpenProcessor) and `test_photos_overlay.py`.

## The camera tool (`hearth/webui/tools/hearth_camera.py`, id `hearth_camera`)

Read-only, Family only (never on Hearth Kids). A copy of OpenRingDetector's `integrations/openwebui/ring_detector_tools.py` (formatted by our hooks, code
unchanged): `house_status()`, `find_events(query, category, days, limit)`, `show_event(event_id)`, `list_visits(who, days, unpaid_only)` and
`show_camera(camera)`. Admin settings: `base_url` (`http://ring-detector-api:8000`), `api_key` (`${RING_DETECTOR_READ_TOKEN}`, the app's GET-only key),
`timeout_s`. Links come from the app's own `PUBLIC_URL`. Setup: `docs/HEARTH.md`, "Home camera (OpenRingDetector)". Its tests live in the OpenRingDetector repo.

## The transcripts tool (`hearth/webui/tools/hearth_transcripts.py`, id `hearth_transcripts`)

Read-only, Family only (never on Hearth Kids). `find_transcripts(query, speaker, date_from, date_to, limit)`, `read_transcript(recording, page)`, `read_summary(recording)`
and `list_speakers(name)`; `recording` is a file id or `[n]` of the last search in the same chat (kept in memory per user and chat: 256 chats, 4 hours). A
transcript page is 60 lines; the page cursors seen are kept, so reading in order is one request a page and a jump forward walks at most 8 pages. Every result
and page carries a deep link into OpenTranscribe (`?t=<seconds>` at the moment said, `?view=summary`). It signs in with an ordinary OpenTranscribe account
(`default_username`/`default_password`, per person `opentranscribe_username`/`opentranscribe_password`), keeps the bearer token in memory and refreshes it;
OpenTranscribe's service tokens cannot reach search. Other admin settings: `transcribe_url`, `web_url`, `timeout_s`, `max_results` (10 at most). Details, the
owner's steps and the routes used are in `docs/HEARTH.md`, "Transcripts (OpenTranscribe)". Tests: `tests/hearth/unit/test_transcripts_tool.py` (fake
OpenTranscribe) and `test_transcripts_overlay.py`.

## Changing them

Edit the JSON and run `scripts/hearth.sh configure --only models` (it also installs the tools). A user picks another image or video model with the
"+" menu next to Image and Video in the chat (Open WebUI image and video docs). The model's defaults apply only in the browser; API callers must send
`tool_ids` and `features` themselves.

## Why no custom generation tool

This is about pictures and video. The built-in tools already save the result, show it in the chat and the gallery, and follow the user's permissions. A copy would need to repeat all of that. Music and sound effects have no built-in tool, so `hearth_sounds` exists.
