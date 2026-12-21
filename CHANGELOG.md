# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Model layers for Muse Glimmer 1.5 (BF16 two-card, community FP8, community GPTQ INT4 with Meta's drafter, INT4 GGUF on llama.cpp), Inkling 2 Mini, Gemma 4 (31B and 12B QAT INT4), Qwen3.8-27B (FP8 and INT4) and Qwen4-35B-A3B (community INT4 on the official `qwen4` vLLM image), started with `scripts/stack.sh`.
- Model archive: pinned, checksum-verified downloads from manifests (`scripts/archive_models.sh`, `models/*.manifest`), vetting scripts for third-party quantizations, and a model test matrix with saved results.
- Local coding agent setup: OpenCode install and local-only config (`opencode/`), serving settings for agents, and a tool-call loop probe.
- Coding-agent bake-off (paused after the first full build; Glimmer 1.5 INT4 is the reference): the LabBoard job definition (spec, prompt, standards), an unattended runner with independent gates and acceptance checks, a queue runner, per-run settings capture, walkthrough GIF tooling and a generated comparison report.
- Documentation: model guide, bake-off guide, serving guide, documentation index.

### Changed
- README restructured around the two purposes: the Open WebUI chatbot and local coding agents.
- Gemma 4 31B layer defaults reflect what one 48 GB card can hold for a single request (47,104 tokens); fp8 KV cache is refused on Ampere GPUs.
