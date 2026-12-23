# Documentation index

## Chatbot (Open WebUI)

The household setup (one Open WebUI on the home network, accounts, documents, images, video, speech, gallery) is [`HEARTH.md`](HEARTH.md). The basic setup guide is the top-level [`README.md`](../README.md) (Quick Start, services, switching models, vLLM settings, document extraction, troubleshooting).

One sign-in for the household's apps on the home network (HTTPS, passkeys, the Pi-hole step) is [`GATE.md`](GATE.md).

## Models and what they are good for

| Document | Read it for |
|---|---|
| [`MODEL_GUIDE.md`](MODEL_GUIDE.md) | which model for coding agents, image labeling and video; speed, accuracy, size, the command to start each |
| [`model_inventory.md`](model_inventory.md) | every model stored on the NAS, where it came from, how it was verified |
| [`glimmer_inkling_notes.md`](glimmer_inkling_notes.md) | the test results: speed, image labeling, video, context length, tuning, vetting of third-party quantizations, lessons |
| [`test_results/`](test_results/) | the raw result files behind those numbers (`RESULTS.md` is the summary) |

## Local coding agents

| Document | Read it for |
|---|---|
| [`local_coding_agent.md`](local_coding_agent.md) | installing OpenCode, the local-only config, using the same skills and standards |
| [`HEARTH_BUILD.md`](HEARTH_BUILD.md) | the household's coding agent: a chat that builds, tests and saves a project in a sandbox |
| [`HEARTH_FORK.md`](HEARTH_FORK.md) | every change in our Open WebUI fork, why it exists and how to move it to a new release |
| [`serving_for_coding_agents.md`](serving_for_coding_agents.md) | the vLLM and OpenCode settings that make an agent work (context, templates, reasoning, KV cache) |
| [`BAKEOFF.md`](BAKEOFF.md) | the experiment: the job, the models and settings, how a build runs, what is measured, how to add a model |
| [`bakeoff_report.md`](bakeoff_report.md) | the comparison (generated from `agent_runs/`) |
| [`agent_runs/`](agent_runs/) | per-run data: settings, token and churn report, gates, acceptance, screenshots, walkthrough GIFs |
| [`design/`](design/) | the job definition: product spec, agent instructions, the prompt (`labboard2_*`), the first version (`labboard_*`) and the plans |
