# Plan: better document search for Hearth (embedder, reranker, hybrid)

Draft, 2026-12-22. For a fresh agent to execute. Background and model survey: the open-suite repo,
`docs/research-rag.md` (private; the facts used here are repeated below). Nothing in this plan is built.

## 1. Goal and what is wrong today

Questions about uploaded documents (and later the Knowledge base) should find the right passages. Today:

- Parsing is already good: Docling (`CONTENT_EXTRACTION_ENGINE=docling`, GPU 0, in `compose/hearth.yaml`).
- Embedding is Open WebUI's default `sentence-transformers/all-MiniLM-L6-v2` (about 22M parameters, short context),
  run on the CPU inside the web container (`backend/open_webui/config.py` `EMBEDDING_MODEL`).
- No reranker (`RERANKING_MODEL` empty), hybrid search off (`ENABLE_HYBRID_SEARCH` false by default).
- Chunking is the default: `CHUNK_SIZE` 1024, `CHUNK_OVERLAP` 100, markdown-header splitter on.

## 2. What is an ML model and what is not

| Piece | ML model? | Size (weights only, computed from parameter counts) |
|---|---|---|
| Embedder | yes | MiniLM 22M (<0.1 GB); EmbeddingGemma 2 text-only 270M (about 0.5-1.5 GB; whole model 740M with image and audio parts); Qwen3-Embedding 0.6B about 1.2 GB, 4B about 8 GB, 8B about 16 GB |
| Reranker | yes | Qwen3-Reranker 0.6B about 1.2 GB, 4B about 8 GB |
| Hybrid search (keyword plus meaning) | no | none: BM25 in code, `HYBRID_SEARCH_BM25_WEIGHT` default 0.5 |

Real serving needs more than weights (plan on 2-3 GB each for the 0.6B models). Embeddings that are bf16 or fp32 only:
EmbeddingGemma 2 gives NaN in fp16 (research note). Check each model card before choosing a dtype.

## 3. Open WebUI settings that already exist (v0.14.3 source, no fork change needed)

Environment names (all read in `backend/open_webui/config.py`; most are also editable in Admin > Settings > Documents and
are then kept in the database, so `scripts/hearth_configure.py` must set them, not only the compose file):

- Embedding: `RAG_EMBEDDING_ENGINE` (`openai` = any OpenAI-compatible `/v1/embeddings`), `RAG_EMBEDDING_MODEL`,
  `RAG_OPENAI_API_BASE_URL`, `RAG_OPENAI_API_KEY`, `RAG_EMBEDDING_BATCH_SIZE`, `RAG_EMBEDDING_QUERY_PREFIX` and
  `RAG_EMBEDDING_CONTENT_PREFIX` (some models need a task prefix: read the model card).
- Reranking: `RAG_RERANKING_ENGINE`, `RAG_RERANKING_MODEL`, `RAG_EXTERNAL_RERANKER_URL` (default shape
  `http://host/v1/rerank`, `retrieval/models/external.py`), `RAG_EXTERNAL_RERANKER_API_KEY`, `RAG_TOP_K_RERANKER`.
- Hybrid and retrieval: `ENABLE_RAG_HYBRID_SEARCH`, `RAG_HYBRID_BM25_WEIGHT`, `RAG_TOP_K`, `RAG_RELEVANCE_THRESHOLD`,
  `RAG_FULL_CONTEXT` (put whole files in the prompt; good for a few pages with Glimmer's 262k context).
- Chunking: `CHUNK_SIZE`, `CHUNK_OVERLAP`, `TEXT_SPLITTER`, `ENABLE_MARKDOWN_HEADER_TEXT_SPLITTER`.
- Changing the embedding model makes every stored vector wrong: existing knowledge bases must be re-indexed
  (Admin > Settings > Documents > re-index). Plan a re-index step and tell the owner.

## 4. Where the models run (GPU rule)

GPU 0 is ours but holds Glimmer (about 29-31 GiB) and Docling; GPU 1 and 2 belong to OpenTranscribe when it reserves them
(`tools/gpu-lease` in the open-suite repo; Hearth models already take leases). Placement, in order of preference:

1. GPU 1 (3080 Ti, 12 GB) through a GPU lease, when free: both 0.6B models fit.
2. GPU 0 (about 17 GiB free) through a lease: fits, but competes with picture models on that card.
3. CPU: acceptable for the embedder on small uploads; bad for large PDFs and for the reranker.

Serve them as on-demand model entries in `hearth/registry.yaml` behind the model controller (the way picture models are),
with an OpenAI-compatible `/v1/embeddings` and `/v1/rerank`. Serving software is an open choice to settle with the
documentation first (decision S below): vLLM pooling models (already in our stack; check the pinned vLLM-Omni/vLLM image
supports embedding and rerank for the chosen models), or Hugging Face text-embeddings-inference. Read the docs of the
pinned versions and cite them in the lane's report; do not hand-roll a server.

## 5. Experiment first (decides everything else)

Build a small evaluation before changing Hearth: 30-50 questions with known answers over 10-20 of the owner's own documents
(the owner chooses and approves the files; they stay out of the public repo, in `.claude/work/`). Compare, with the same
Docling parsing and chunking:

| Run | Embedder | Reranker | Hybrid |
|---|---|---|---|
| A (today) | MiniLM | none | off |
| B | MiniLM | none | on |
| C | EmbeddingGemma 2 text-only | none | on |
| D | Qwen3-Embedding 0.6B | none | on |
| E | the better of C/D | Qwen3-Reranker 0.6B | on |
| F | the better of C/D | Qwen3-Reranker 4B | on (only if E shows reranking helps) |

Metrics: hit rate at 5 (is the answering passage in the top 5), mean reciprocal rank, latency per query and per
document, peak GPU memory. Run one GPU job at a time under the lease tool, capped, nice 19; book GPU time with the other
projects over relay. Results: `docs/test_results/hearth/<date>-retrieval/` as tables only (no document text).

Also run the same questions with `RAG_FULL_CONTEXT` on for documents under about 50 pages: with Glimmer's context it may beat
any retrieval, and costs nothing to serve.

## 6. Build steps after the experiment (one lane per row, light checks, merged `--no-ff`)

1. Registry entries for the chosen embedder and reranker, with memory figures measured in step 5, leases, and a keep-warm
   time that matches the rest (10 minutes).
2. `scripts/hearth_configure.py`: a `retrieval` step that sets the engine, model, base URL, key, prefixes, hybrid, top-k and
   reranker in Open WebUI; `--dry-run` support and unit tests like the other steps.
3. A re-index runbook and, if the API allows, a configure option for it.
4. Connections strip entry for the embedder and reranker (`registry.yaml` `connections:`), so Library > Tools shows them.
5. Docs: `docs/HEARTH.md` section, `docs/HEARTH_SERVING.md`, CHANGELOG.
6. Wave: re-run the step 5 questions through the live Open WebUI (upload a document, ask in chat) and keep the numbers.

## 7. Later (not this plan)

- One shared embedding space for documents, photos, audio and video (EmbeddingGemma 2 multimodal) belongs to the OpenSuite
  portal (`docs/plans/opensuite-portal.md` in the open-suite repo); decide it after this experiment.
- A retrieval service over the suite's Postgres index replaces Open WebUI's own only if it beats run E on the same questions.
- Granite Docling V2 or another vision parser for scanned pages: test separately on the owner's scans.

## 8. Checks and standards

- Tests: configure-step unit tests (red then green), registry schema tests, an evaluation script with its own unit tests for
  the metrics; no real documents or embeddings in the repo (public).
- Docs before code: each lane cites the pinned versions' docs it used (Open WebUI v0.14.3 source, the serving software).
- No dead code, no copy of what Open WebUI already does; the only new code is registry entries, configure step and the
  evaluation script.

## 9. Decisions for the owner

- **D1** Which folder of documents may be used for the evaluation (and may their text be sent to the small local models only)?
- **D2** Serving software: vLLM pooling or text-embeddings-inference (settled by reading docs, then confirm).
- **D3** Where the models live while OpenTranscribe holds GPU 1 and 2: GPU 0, or CPU only for the embedder until it is released?
- **D4** After the experiment: adopt the winner as the Hearth default and re-index existing knowledge bases.

## Model card facts: EmbeddingGemma 2 (read 2026-12-23)

Source: https://huggingface.co/google/embeddinggemma-2 (README). Not gated, Apache 2.0, no token needed.

- One 1.49 GB `model.safetensors` (740M parameters: 270M text, 170M vision, 300M audio). Text only loads 270M with
  `config_kwargs={"vision_config": None, "audio_config": None}` in SentenceTransformers.
- 768-dimension vectors, shortenable to 512, 256 or 128 (queries and documents must use the same size); 8,192-token context.
- bfloat16 or float32 only: float16 silently gives NaN or bad vectors.
- Text needs task prefixes: query `task: search result | query: {query}`, document `title: {title or none} | text: {content}`.
  Open WebUI v0.14.3 has `RAG_EMBEDDING_QUERY_PREFIX` and `RAG_EMBEDDING_CONTENT_PREFIX` (config.py) and
  `SENTENCE_TRANSFORMERS_MODEL_KWARGS` (env.py), so run C can be done with settings only. Its built-in engine cannot pass
  `config_kwargs`, so in-process it loads all 740M; serving it as an external embeddings endpoint, text only, is the
  alternative to measure.
