# Remaining Hearth tests, split by the GPU they need (2026-12-21)

OpenTranscribe holds GPU 1 and 2 for its release round (START mail 2026-12-21). Until its done-note nothing of Hearth, OpenSpeakers or
OpenAudio runs there. GPU 0 (A6000, 49140 MiB) is ours: Glimmer about 27.7 GiB, Docling 0.9 to 4 GiB, about 18 GiB free.

## Now: GPU 0 or CPU only

| Item | Where | Pass when |
|---|---|---|
| Documents: text PDF and a scanned (image-only) PDF uploaded in chat | GPU 0 (Docling) | the answer quotes facts from both; Docling's log shows the parse |
| Image upload: ask about a photo | GPU 0 (Glimmer vision) | the answer describes it correctly |
| Long chat: about 200k tokens with a fact near the start | GPU 0 | the fact comes back; time to first token recorded |
| Code: "Hearth Code" preset, then OpenCode on a small task, context limit 262144 | GPU 0 | code runs and its test passes |
| Transcription of a clip | CPU (OpenSpeakers) | text matches the known sentence |
| OpenAudio clean | CPU | done 2026-12-21 |
| OpenAudio diarize, transcribe, separate, tag through chat | GPU 0 slice lent to OpenAudio (up to 9 GiB) | each returns a usable answer |
| Voices, voice cloning with consent, kokoro and f5-tts | GPU 0 slice lent to OpenSpeakers (up to 4 GiB) | audio file in the gallery; cloning refuses without consent |
| Images: FLUX.3, klein 4B, and switching, in one-card | GPU 0, after the lent slices are given back | picture in the gallery |

The lent slices and an image model do not fit on GPU 0 together, so images run after the agents have stopped their GPU 0 workers.

## After OpenTranscribe's done-note: GPU 1 and 2

`HEARTH_PROFILE=home scripts/hearth.sh up`, then: full phone family test (image and video in one session), image to video, FLUX.2 dev,
large voices (VibeVoice, Fish Speech, Dia), and the `two-card` Glimmer drafter settings if wanted.

## Needs David

Reboot test (everything is `restart: unless-stopped`), and the push of `feat/hearth` (history scan first).
