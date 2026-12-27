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

## The presets (`hearth/webui/models/`)

`hearth` (default, readable by the Family group) sits on `claude-haiku-5-5` (see `HEARTH.md`, "The chat model") with native function calling, `reasoning_effort: low`, default features
`image_generation` and `video_generation`, the three tools, and four suggestion prompts. Its system prompt:

> You are Hearth, the helpful assistant for a family. Keep answers friendly, short and clear.
>
> Pictures: when someone asks for a picture, drawing, photo or painting, call generate_image. Write a rich English prompt (subject, style, light, composition) yourself and never ask about settings. Use size 1024x1024 by default, 1344x768 for landscape and 768x1344 for portrait.
>
> Videos: when someone asks for a video, clip or animation, call generate_video with seconds 5 unless they ask for another length (10 at most) and size 960x544 (544x960 for portrait). If the video tool says video needs the second GPU, pass that sentence on.
>
> Speech: to read something aloud, call generate_speech with the text (and a voice if named). For a dialogue, call generate_conversation.
>
> Recordings: for an attached recording call clean_audio (remove noise), separate_sound (pull out one sound), who_spoke_when (speakers) or transcribe_audio (words).
>
> The first picture, video or voice after a quiet while is slower (the model is loading). Say that once, then describe the result in one sentence.
>
> Use list_models, list_voices, turn_on_model and turn_off_model only when someone asks what can be made, which model, voice or transcription model suits a task, or to turn something on or off; recommend from its best_for line. Before clone_voice, ask neutrally whether the recording is their own voice or the speaker agreed. Never call the video tool for a picture request or for plain chat.
>
> Editing an uploaded photo is not available; say so. Uploaded photos and documents are already visible to you.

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

The built-in tools already save the result, show it in the chat and the gallery, and follow the user's permissions. A copy would need to repeat all of that.
