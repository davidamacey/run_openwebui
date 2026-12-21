# Which model for which job (one 48 GB RTX A6000)

Measured on this machine (superserver, vLLM in Docker, llama.cpp for GGUF). "Not tested" means exactly that. Numbers come from
[`glimmer_inkling_notes.md`](glimmer_inkling_notes.md) and `test_results/`; coding-agent results are in [`bakeoff_report.md`](bakeoff_report.md).

## At a glance

| Model | Format, size | Engine and layer | Speed (1 stream) | Image labeling (40 crops) | Video | Coding agent |
|---|---|---|---|---|---|---|
| **Muse Glimmer 1.5 30B** (Meta) | community GPTQ INT4, 21 GB, + Meta drafter | vLLM, `glimmer-gptq+glimmer-gptq-draft`, port 8018 | 121 tok/s | **35/40 (88%)**, 6.3-8.6 crops/s | native (see below) | built LabBoard v2 in 46 min at effort `high`; xhigh pending |
| Muse Glimmer 1.5 INT4 GGUF (Meta) | 17 GB | llama.cpp, `gguf`, port 8015 | 105-111 tok/s | 3.0-3.5 crops/s | native | not run |
| Gemma 4 31B (Google) | QAT INT4, 22 GB | vLLM, `gemma4`, port 8020 | 31.5 tok/s | 33/40 (82%), 1.5 crops/s | not tested | in the bake-off |
| Gemma 4 12B (Google) | QAT INT4, 9.6 GB | vLLM, `gemma4`, port 8021 | 67.3 tok/s | 28/40 (70%), 1.25 crops/s | per its card: text, image, video frames, audio; not tested | backup only |
| Qwen3.8-27B (Qwen) | official FP8, 29 GB | vLLM, `qwen`, port 8019 | 22.6 tok/s | 20/40 (50%), 0.84 crops/s | not tested | in the bake-off |
| Qwen3.8-27B INT4 (RedHatAI) | INT4, 19.5 GB | vLLM, `qwen-int4`, port 8022 | not measured | not measured | not tested | in the bake-off |
| Qwen4-35B-A3B (Qwen) | community AWQ INT4, 38 GB; official FP8 is 57 GB and does not fit one card | vLLM official `qwen4` image, `qwen4`, port 8023 | not measured | not measured | not tested | in the bake-off |
| Inkling 2 Mini (Meta) | official weights | vLLM `inkling` (needs Hopper or newer: does not start on Ampere); llama.cpp IQ4_NL GGUF works, port 8016 | see notes | see notes | see notes | not run |

Start any layer: `scripts/stack.sh <layer> up -d <service>` (always name the services; GPU 0 holds one model layer at a time).
Weights live under `/mnt/nas/ai/models/<family>/`, each with a model card.

## Coding agents (OpenCode and similar)

What an agent needs from the server, and what we found:

- **Context equal to the agent's limit.** OpenCode's own prompt and tools are about 19k tokens before any work. Set the OpenCode
  `limit.context` to the server's `--max-model-len`, otherwise it compacts the conversation every step and the model appears to loop.
- **Chat template and parsers for tools.** Without Gemma's tool chat template an agent never saw its tool results. Parsers: Glimmer
  `muse_glimmer`, Qwen3.8 `qwen3_coder` + `qwen3`, Qwen4 `qwen4` + `qwen4`, Gemma `gemma4` + `--chat-template examples/tool_chat_template_gemma4.jinja`.
- **Reasoning on, at the strongest level offered.** Glimmer `reasoning_effort: xhigh` (the card recommends high or xhigh for coding and agents);
  Gemma needs `chat_template_kwargs.enable_thinking: true` (its template default is off); Qwen thinks by default.
- **Prefix caching on (default).** Every step resends the whole conversation; Glimmer measured 98% cache hits.
- **Sampling from the model card, never greedy.** Glimmer and Gemma: temperature 1.0, top_p 0.95, top_k 64. Qwen: top_k 20.
- **A KV cache big enough for one long request, not many short ones.** Gemma 31B on one A6000 holds about 48k tokens for a single
  request (the 103k figure from the tests was the pool across sequences). fp8 KV cache is refused on Ampere (compute capability 8.6).
- One agent is one stream: few sequences (1-4) and 8-16k prefill chunks are enough.

Full table of flags and the reasoning: [`serving_for_coding_agents.md`](serving_for_coding_agents.md). The agent setup (install,
config, skills): [`local_coding_agent.md`](local_coding_agent.md). Run a model through the real task: [`BAKEOFF.md`](BAKEOFF.md).

## Image labeling and vision

Task used: label vehicle crops (the killboy classes) from a fixed 40-image set, plus a 13-check chat suite and a COCO recall sample.

- **Best: Glimmer INT4 on vLLM with the drafter.** 35/40 and 6.3-8.6 crops/s on one card, faster than the BF16 two-card setup (5-6.8 crops/s)
  and better than every other model tested. The Glimmer INT4 GGUF on llama.cpp is slower (3.0-3.5 crops/s concurrent) but simple to run.
- **Gemma 4 31B** is the next most accurate (82%) at a fifth of Glimmer's speed; **Gemma 12B** is a fast fallback (70%).
- **Qwen3.8-27B FP8** scored 50% on this set; it is the weakest here for this job.
- One class pair (cruiser bike vs touring bike) is confused by every model; the class catalog in the prompt did not fix it.
- Gemma 4 vision needs `--dtype bfloat16` (float16 outputs only `<pad>` tokens for images; vLLM issue #40290).
- Crop size, contact sheets versus single crops and the vLLM tuning runs are in the notes, sections 6.0-6.2 and "Image labeling speed: what to change".

## Video

Tested with Glimmer only (the others: not tested).

- Native video works on vLLM (`video_url` part with a data URL) and llama.cpp. The server samples about 2 frames per second (up to 600),
  pairs them and adds time markers. About **270 tokens per second of video** above 480p; frames above roughly 720p are capped to the same
  token budget, so 1080p only adds time.
- A 20 s clip costs 3,214 tokens at 480p and 5,374 at 720p/1080p; as 20 separate still images it costs 24,150. Native video is 4.5x cheaper
  and faster (vLLM GPTQ + drafter: 11.8-20.3 s; llama.cpp: 17-27 s).
- On a 12 s red/green/blue test clip both servers listed the colours in order with start times within 1 s. Audio is ignored.
- Limits (from sources, not tested here): about 300 s per clip (600 frames, ~77k tokens), llama.cpp needs `ffmpeg`, MP4s with the index at the
  end can yield zero frames (llama.cpp issue #24429). Use `scripts/eval_video.py` to reproduce.
- Gemma 4 12B's card lists video-frame and audio input; we have not run it.

## Choosing quickly

| Need | Use |
|---|---|
| Image or video labeling at volume on one card | Glimmer INT4 + drafter (vLLM) |
| A local coding agent | see `bakeoff_report.md`; Glimmer INT4 has the working reference build so far |
| Small and fast, text and images | Gemma 4 12B QAT |
| Newest Qwen, dense | Qwen3.8-27B (FP8 or INT4); no dense Qwen4 has been released |
| Qwen4 | only the 35B-A3B mixture-of-experts exists; the INT4 community build fits one card, the FP8 does not |
| Two cards free and BF16 quality | Glimmer BF16 TP2 (`glimmer`), 84 tok/s |
