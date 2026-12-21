# Lane D: chat tools and presets (images, video, switchboard, system prompts)

**Goal:** a family member types "a watercolour of our dog on a beach" or "a 5 second video of waves" into the default Hearth chat with no
settings and Glimmer makes it; "turn on video" or "what can you make right now?" works from chat; a coding preset exists for coding help.

**Premise:** Open WebUI v0.14.3 already ships the generation tools: `tools/builtin.py generate_image(prompt, size, image_urls)` and
`generate_video(prompt, seconds, size, image_urls, video_urls, audio_urls)`, offered when the model has the capability, the built-in tool
category is on, the feature is on in the chat and the user has the permission (`utils/tools.py` 1012-1032). So this lane writes no generation
tool: it turns those on by default through a model preset, adds one small workspace Tool for model on/off and status, and writes the prompts.

**Worktree:** `/mnt/nvm/repos/run_openwebui/.claude/worktrees/tools` on branch `hearth/tools` from `feat/hearth`. Never push, merge, stash or
touch another checkout. Shared `.venv` (W0.2); install nothing.

**Depends on:** the contract only. Calls the gateway endpoints of contract section 6 (built by B); installed by A's configure script, which
reads `hearth/webui/tools/<id>.py`, `<id>.valves.json` and `hearth/webui/models/<id>.json`. Parallel with A, B, C.

**Read first (only these):** `00_contract.md` (sections 1, 3, 6, 9); Open WebUI clone (read only): `backend/open_webui/tools/builtin.py`
327-540, `utils/tools.py` 795-1040 (`get_model_capability`, `is_builtin_tool_enabled`, feature gating), `models/models.py` (`ModelForm`,
`ModelMeta`, `ModelParams`), `models/tools.py` (`ToolForm`, `ToolMeta`), `src/lib/components/workspace/Models/Capabilities.svelte`
(capability and feature keys), `ModelEditor.svelte` 520-560 and 820-900 (how `meta` and `params` are saved). Docs to cite (fetch with
`gh api repos/open-webui/docs/contents/<path>`): `docs/reference/plugins/tools.mdx`, `docs/reference/plugins/arguments-and-valves.mdx`,
`docs/reference/plugins/events-and-ui.mdx`, `docs/reference/api/tools-and-runs.md`, `docs/features/tools/built-in-tools.md`; and
docs.openwebui.com/features/images and /features/images/video.

**Out of scope:** the gateway and registry (B), the configure script (A), any Open WebUI source change (C).

**Model and effort:** Sonnet, medium.

**Standards:** the Tools reference: public `async def` methods only, `self.valves = self.Valves()` in `__init__`, helpers start with `_`,
docstrings with `:param` become the schema; timeouts on every call (`aiohttp.ClientTimeout`, aiohttp ships with Open WebUI; the Tool
Sandbox stays off, its worker forbids aiohttp, tools.mdx "Writing tools for the Tool Sandbox"); never echo the API key; status events
`{"type":"status","data":{"description":...,"done":...}}` end with `done: True`; `rules/python.md`; red-then-green tests.

**Docs and libraries first:** no new tool where a built-in one does the job; aiohttp for HTTP inside Open WebUI; `aioresponses` (maintained
aiohttp mock) for tests.

## Do

1. `hearth/webui/tools/hearth_switchboard.py` (id `hearth_switchboard`), header docstring `title: Hearth Switchboard`, `description`,
   `version: 0.1.0`. `Valves`: `gateway_url: str = "http://hearth-gateway:8000"`, `api_key: str = ""`, `timeout_s: int = 10`.
   Methods and the schemas Open WebUI will derive from them (write these docstrings verbatim):
   - `list_creative_models(self, __event_emitter__=None) -> str`: "List the image and video models, whether each is ready, loading, off or
     unavailable, and on which GPU." No parameters. Returns short plain text, one line per model, from `GET /v1/hearth/status`.
   - `turn_on_model(self, model: str, __event_emitter__=None) -> str`: "Start loading an image or video model now, so the next picture or
     video is quick. :param model: The model id or name, or just "image" or "video" for the default one." Resolves names and the two
     words against the status feed (`kind`, `available`), `POST /v1/hearth/models/{id}/load`, emits a status line with `expected_load_s`.
   - `turn_off_model(self, model: str) -> str`: "Unload an image or video model to free the GPU for others. :param model: as above."
     `POST .../unload`; on 409 answers that a video is still being made.
   Unavailable models answer with the feed's `reason` ("needs the second GPU"). Errors return a sentence for the user, never a traceback.
   `hearth_switchboard.valves.json`: `{"gateway_url": "http://hearth-gateway:8000", "api_key": "${HEARTH_API_KEY}", "timeout_s": 10}`.
2. `hearth/webui/models/hearth.json` (`ModelForm` body; every key read from `models/models.py` and `Capabilities.svelte`, list any key you
   could not confirm): `id: "hearth"`, `base_model_id: "muse-glimmer-gptq"`, `name: "Hearth"`, public read `access_grants`, `meta` with
   `description`, `capabilities` (vision, file_upload, image_generation, video_generation true; code_interpreter and web_search false),
   `defaultFeatureIds: ["image_generation", "video_generation"]`, `builtinTools` with `image_generation` and `video_generation` true,
   `toolIds: ["hearth_switchboard"]`, four `suggestion_prompts` (one image, one video, one document question, one homework help);
   `params`: `function_calling: "native"`, `reasoning_effort: "medium"`, `system` = the prompt of step 3. No sampling overrides (the server applies
   the model card's via `--generation-config auto`).
3. Hearth system prompt (in the JSON, also shown in the docs), under 250 words, covering: friendly short answers for a family; when the user
   asks for a picture, drawing, photo or painting call `generate_image` straight away with a rich English prompt (subject, style, light,
   composition), never ask about settings; sizes `1024x1024` default, `1344x768` landscape, `768x1344` portrait; when the user asks for a
   video, clip or animation call `generate_video` with `seconds` 5 unless asked (max 10) and `size` `960x544` (portrait `544x960`); say once
   that the first picture or video after a quiet while takes longer because the model is loading; describe the result in one sentence after
   it appears; use the switchboard tools only when the user asks what can be made or asks to turn something on or off; never call the video
   tool for a picture request or for plain chat; photo edits are off (Q11), so say plainly that editing an uploaded photo is not available; when the
   video tool answers that video needs the second GPU, pass that sentence on; images the user uploads are seen directly (vision) and documents are already in context.
4. `hearth/webui/models/hearth-code.json`: `id: "hearth-code"`, same base, no image/video default features, `reasoning_effort: "high"`,
   a short coding-helper system prompt (explain then show code, ask for the error text, never invent APIs). Note in docs that OpenCode on
   the host talks to the same Glimmer server directly (contract section 7).
5. Tests `tests/hearth/unit/test_switchboard_tool.py` (load the file with `importlib.util.spec_from_file_location`; `aioresponses`): list
   formatting from a sample feed; "video" resolves to the available video model; unknown model answer; 409 on unload; timeout answer;
   missing `api_key`; the key never appears in any returned string or status event; every status sequence ends `done: True`.
   `tests/hearth/unit/test_presets.py`: JSON parses, ids are unique, `toolIds` exist as files, `defaultFeatureIds` are a subset of the
   capabilities set true, system prompt under 250 words and mentions both tool names. Add paths to the `unit` tier.
6. `docs/hearth_chat_tools.md`: what each tool does with its schema, the two presets and their prompts, how to change them (edit the JSON,
   run `scripts/hearth.sh configure --only models`), how a user picks another image or video model (the "+" menu next to Image/Video, per the
   Open WebUI docs), and why no custom generation tool exists.
7. `tests/hearth/wave/test_tool_calling.py` (marker `wave`, coordinator only): through `POST /api/chat/completions` with `model: hearth`,
   `features` and `tool_ids` sent explicitly (tools-and-runs.md: model defaults apply only in the browser), 10 runs each of the two family
   prompts and of three plain chat prompts; records the tool called and its arguments; passes at >= 9/10 correct tool and 0 wrong-tool calls.

## Done when

`.venv/bin/pytest -v tests/hearth/unit/test_switchboard_tool.py tests/hearth/unit/test_presets.py` green, each test seen red first;
`ruff check` and `ruff format --check` on the tool; `python3 -m json.tool` on both presets; `pre-commit run --files <touched>` green.

**Light checks only.** No Open WebUI, no gateway, no GPU, no `--all-files`.

## Commit plan

1. `feat(hearth): switchboard tool for model status and on/off`
2. `feat(hearth): Hearth and Hearth Code model presets with system prompts`
3. `test(hearth): tool-calling wave test (pending wave run)`
4. `docs(hearth): chat tools and presets guide`

**Pending wave run:** step 7; the tool installed by the configure script and callable from a real chat; the status line in chat while loading.

**Hand-back (under 15 lines):** commits; red-then-green proof; hooks green; docs cited; preset keys that could not be confirmed; pending wave
items; cleanup; the nine corner-cut answers from `brief-template.md`.
