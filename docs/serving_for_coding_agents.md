# Serving local models for coding agents (OpenCode + vLLM)

Status: the settings below marked **applied** are in the compose layers and `opencode/opencode.jsonc`.
Settings marked **to test** are candidates; each is compared with the baseline by `scripts/tool_loop_probe.py`
and by an unattended LabBoard v2 run, and the result is recorded in `docs/glimmer_inkling_notes.md` section 6.6.

## Why this exists

The first Gemma 4 31B runs under OpenCode looped: 452 identical `read AGENTS.md` calls in 79 minutes, 0 files,
and a flat ~18.8k-token input on every step (the conversation never grew). Glimmer on the same agent finished
the v1 build in 23 minutes. Model quality is not the only explanation; the serving and agent settings have to match first.

## Rules that apply to every model

| Setting | Value | Why | State |
|---|---|---|---|
| OpenCode `limit.context` | equal to the server `--max-model-len` | OpenCode compacts the conversation against this number. A 32768 limit with a ~19k-token agent prompt means compaction on nearly every step, which looks exactly like the Gemma loop. | applied (hypothesis, to test on Gemma) |
| Server `--max-model-len` | 98304 (Gemma 31B, KV ceiling ~103k), 131072 (others) | An agent needs room for its prompt (~19k), file reads and tool output. | applied |
| `--max-num-seqs` | 4 | One agent is one stream; extra slots only cost KV memory. | applied (Qwen, Gemma) |
| `--max-num-batched-tokens` | 16384 | Chunked prefill size: the ~19k prompt and big file reads prefill in 2 chunks instead of many. | applied (Qwen, Gemma); Glimmer layer already tuned |
| Prefix caching | on (default) | Each step resends the whole conversation. Glimmer v1 measured 98% hit rate, 10.3M prompt tokens served mostly from cache. | verified on Glimmer, to check on Qwen and Gemma |
| Sampling | from the model card, sent in the request `body` | Glimmer/Gemma: temp 1.0, top_p 0.95, top_k 64. Qwen: top_k 20. vLLM already applies `generation_config.json` by default. | applied |
| Tool parser and chat template | Glimmer `muse_glimmer`; Qwen `qwen3_coder` + `qwen3`; Gemma `gemma4` with `examples/tool_chat_template_gemma4.jinja` | Wrong template or parser turns tool calls into plain text. | applied |
| Reasoning effort | `high` for Glimmer | Planning and multi-file edits. | to test |
| Speculative decoding | Glimmer DFlash drafter (`glimmer-gptq-draft`) | 121 tok/s vs lower without. | applied for Glimmer |
| Qwen MTP | `--speculative-config '{"method":"mtp","num_speculative_tokens":3}'` | Decode is memory-bound; MTP raises tokens per step on a single stream. | to test (override layer) |
| `--performance-mode interactivity` | on | Favors single-stream latency over throughput. | to test |

## Separating server problems from agent problems

`scripts/tool_loop_probe.py` replays a three-step agent conversation (list dir, write `hello.py`, finish) with faked
`read`/`write` tools straight at the vLLM endpoint, and prints the prompt tokens per step. A healthy server shows
growing prompt tokens and a different tool call each step.

1. Probe passes, OpenCode loops: the problem is the OpenCode config or message format (check `limit.context`, compaction).
2. Probe loops: the problem is the serving side (chat template, parser, reasoning echo); try `--no-reasoning-echo`,
   with and without `--chat-template`.
3. Both pass: run the LabBoard v2 build and compare gates.

```bash
python3 scripts/tool_loop_probe.py --port 8020 --model gemma4-31b-qat --steps 4
python3 scripts/tool_loop_probe.py --port 8020 --model gemma4-31b-qat --no-reasoning-echo
```

## Order of work

1. Glimmer v2 build (running first; baseline for the other two).
2. Gemma 31B: probe, then the OpenCode run with the new context limit.
3. Qwen3.8 FP8: probe, then the OpenCode run; MTP as a second run if the baseline is slow.
4. Qwen4 only when two GPUs are free and OpenTranscribe has posted its end note.

GPU 0 only, one run at a time; stop when OpenTranscribe mails.

## Reasoning settings per model (bake-off must use the same level)

| Model | Setting | Source |
|---|---|---|
| Glimmer | `reasoningEffort: xhigh` (the model card's default, and it recommends high or xhigh for coding and agent work; the first v2 run used `high`) | OpenCode provider setting |
| Qwen3.8 | thinking on (the template default; Qwen has no effort levels) | chat template |
| Gemma 4 | `chat_template_kwargs.enable_thinking: true` (its template default is OFF) | request body |

The first Gemma 31B v2 round ran with thinking off (template default). That run is kept as a "thinking off" data point and Gemma is re-run with thinking on.

The bake-off rule is the strongest reasoning each model offers: Glimmer xhigh, Qwen and Gemma thinking on. The Glimmer run at `high` stays as a data point; Glimmer is re-run at xhigh.
