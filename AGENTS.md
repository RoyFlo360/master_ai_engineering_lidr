# AGENTS.md

Agent-facing context for this repository. Read this before changing anything.
`README.md` covers how to run the stack; `specs/` records *why* it is shaped the
way it is. When this file and the code disagree, the code wins — then fix this file.

## What this project is

A FastAPI service that turns a **typed project brief** (or a raw meeting
transcription) into a software project estimation. An exact-match Redis cache sits
in front of the LLM (Cache Augmented Generation), so replaying an identical prompt
costs nothing. Three Streamlit apps are HTTP clients of that service.

This is a learning/course project: one process, no auth, no multi-tenancy. Prefer
small, clear, tested changes over generality. In-process state (sessions, the
usage ledger) is still disposable, but since Session 7 there are two databases:
ingestion jobs and pseudonym mappings, and — since Session 8 — the pgvector
`documents`/`chunks` store. Those two survive a restart; nothing else does.

## Layout

```
app/main.py                    FastAPI app, CORS, /health, lifespan; mounts the estimations, sessions, embeddings, retrieval, estimate and ingestion routers
app/config.py                  Settings (pydantic-settings, reads root .env)
app/dependencies.py            lru_cache factories: get_cache, get_llm_wrapper, get_usage_ledger, get_openai_client (None without OPENAI_API_KEY), get_semantic_cache (None unless Redis has RediSearch), get_estimation_service, get_session_store; plus chunk_store / rag_ingest_service / semantic_retriever (None without a key, a Postgres URL and a 1536-dim model) and the eight chunker factories behind build_chunkers/ALL_STRATEGIES
app/routers/estimations.py     the transcription + typed-v1 HTTP endpoints
app/routers/sessions.py        conversational endpoints: POST /sessions, POST /sessions/{id}/estimate, POST /sessions/{id}/estimate-acb, GET /sessions/{id}
app/schemas/estimation_schema.py      transcription request, TokenUsage, EstimationResponse (legacy shape)
app/schemas/new_estimation_schema.py  typed v1: EstimationRequest/Response, EstimationResult, StructuredEstimationResponse + TurnObservation, ACBResponse
app/schemas/critic.py                 CriticFeedback / CriticIssue — the Critic↔Boss contract
app/schemas/acb.py                    BossTrace / ACBIteration — the Actor-Critic-Boss audit trail
app/schemas/usage_schema.py           UsageTotalsResponse for GET /usage
app/services/llm_service.py    legacy OpenAI-client path behind /estimate (its build_system_prompt also feeds /estimate/stream)
app/services/llm_wrapper.py    LiteLLM path: Router + fallback, cache, cost, usage shapes, Instructor structured calls
app/services/cache.py          EstimationCache (Redis, key = sha256 of prompts + knobs)
app/services/semantic_cache.py vector-similarity cache (redisvl + Redis Stack; no-op without RediSearch)
app/services/estimation.py     the pipeline: estimate() (cached, unwired), estimate_conversational() (tier + compression + observation), estimate_with_acb()
app/services/critic.py         independent audit of an EstimationResult → CriticFeedback (degrades to accept on failure)
app/services/boss.py           stateless Actor→Critic→decide orchestrator (accept | iterate | synthesize)
app/services/usage_ledger.py   process-local running totals
app/sessions/models.py         ConversationHistory (sliding user/assistant window) + ProjectMetadata + Session
app/sessions/store.py          in-memory SessionStore (plain dict, not thread-safe) + SessionNotFoundError
app/sessions/heuristics.py     no-LLM metadata extraction: regexes + curated technology vocabulary
app/sessions/metadata_extractor.py  update_metadata: heuristic first, narrow LLM extractor only when it finds nothing structured
app/sessions/tier_resolver.py  runtime audience tier (executive|pm|developer|default) + the rule that fired
app/sessions/compression/      hybrid memory: anchors.py (never evict), summarizer.py (rolling summary), policy.py (orchestrator)
app/attachments/extractor.py   PDF/DOCX text extraction + transcript enrichment
app/attachments/upload.py      httpx multipart fields for the Streamlit client
app/guardrails/input.py        moderation + prompt-injection + PII checks
app/guardrails/output.py       enforce_scope_response low-confidence filter
app/context/examples.py        reference examples for the LEGACY flows
app/prompts/loader.py          Jinja2 loader; prompts live at <use_case>/<version>/<role>.j2
app/embedding_pipeline/        the CORPUS half of RAG: schemas, chunker, chunking/ (Chunker ABC + 8 strategies), analysis/ (cosine, comparator), embedder, ingest_service, retriever, router, store/ (pgvector ORM + repository), SANITY_CHECK.md, COMPARISON_REPORT.md
app/generation/rag/retrieval/  the QUERY half of RAG (Session 10): schemas (RetrievedChunk/RetrievalResult/RetrievalRequest), errors, fusion (RRF), pipeline (the four vector/hybrid x rerank configurations), reranker (cross-encoder), verify_reranker (pre-flight gate), router (/v1/retrieval/search), README.md (the boundary note)
app/generation/rag/            the ESTIMATION chain (Session 10 T0B + Session 11), mounted at /v1/estimate: schemas (EstimationQuery, Citation, SourceReference, EstimatedTask with grounded/sources, GroundedEstimate, request/response), errors (each class carries its HTTP status), observability (per-stage timer), query_reformulator (transcript -> EstimationQuery, non-fatal fallback), context_assembler (pure: <source> blocks with document_id + included_chunks), estimator (the one grounded generation turn), validation (verify_citations -> CitationReport: grounded/dangling/insufficient), idempotency (in-process, 256 entries, FIFO), orchestrator (estimate_from_transcript = the chain order), estimate_router (/v1/estimate/from-transcript + four /stages/*)
app/generation/rag/quality/    Session 12 quality stages: augmentation (compress + edge-load, id-preserving, runs before assembly) and hallucination (median numeric anchor + ONE batched judge call per estimate -> HallucinationReport)
app/generation/agentic/        Session 12 hand-written agent: agent_schemas (AgentStep/AgentTrace/AgentEstimate/AgentRunResult), agent_tools (three flat strict schemas + search_budgets wrapping retrieve()), agent_loop (manual Responses loop, evidence gate), router (/v1/estimate/agent)
app/ingestion/                 Session 7 (extension) data ingestion: catalog, parsers, cleaning, pii, orchestrator, architecture
app/persistence/               Session 7 (extension) SQLAlchemy models + repositories (jobs, pseudonym mappings)
app/routers/ingestion.py       POST /api/v1/ingestion/runs + GET /api/v1/ingestion/jobs/{id}
app/routers/corpus_index.py    Session 12: POST /embeddings/index/runs + GET /embeddings/index/jobs/{id} + GET /embeddings/index/stats
app/routers/runtime_config_router.py  Session 12: GET/PUT /api/v1/config/retrieval
app/runtime_config.py          Session 12 runtime toggles (Redis hash, Settings fallback; never raises)
app/schemas/ingestion.py       ingestion HTTP request/response shapes
scripts/compare.py             cosine similarity CLI for the embedding sanity check
scripts/compare_chunkers.py    chunking-strategy comparison CLI (writes COMPARISON_REPORT.md)
scripts/query_examples.py      idempotent corpus ingest + five query angles (retrieval evidence)
scripts/demo_verify_citations_s11.py  citation acceptance demo: --offline (planted dangling id, no network) / --live (real chain)
scripts/eval_generation_s11.py  RAGAS collector: five golden queries through the real chain -> question/answer/contexts/ground_truth
scripts/score_ragas_s11.py      RAGAS scorer (host only, `uv run --extra ragas`): four metrics + the markdown table
evals/golden_generation_s11.json  five queries with transcripts and corpus-derived ground_truth (Session 11)
streamlit_rag_tab.py           the grounded-RAG tab body: pure row builders + render_rag_tab, mounted by the loader
streamlit_agent_tab.py         the agentic-estimate tab body: pure row builders, describe_api_error (422/503/502 -> sentences), render_agent_tab; renders the refusal message for stopped_reason=out_of_scope
examples/transcripts/          Session-9 probe transcripts (01_clear, 02_ambiguous, 03_hard) + TEMPLATE.md
examples/trace_s09.py          Session-9 trace client: embed a transcript, POST /v1/retrieval/search, print the raw response
arquitectura-actual.md         Session-9 diagnostic deliverable (4 sections + appendix)
data/budgets_sample.json       17 normalized budgets -> 60 chunks (Track B)
data/catalog/catalog.yaml      audited sources with include/review/exclude decisions (Track A)
data/seed/                     budgets, transcripts and the excluded rate card (Track A)
alembic/                       four migrations: pseudonym_mappings + ingestion_jobs; documents + chunks (Postgres-only); the HNSW index on chunks.embedding; chunks.content_tsv + its GIN index (Postgres-only, Session 10)
docs/                          architecture, stack, flows, data model, operations, glossary, decisions
rules/                         development, API, testing, QA, security, documentation and close-out rules
app/prompts/estimation/v1/     system.j2, user.j2, examples.j2  (the typed v1 flow)
app/prompts/estimation/v2/     system.j2, user.j2  (conversational baseline; adds <project_metadata>)
app/prompts/estimation/v3/     system.j2, user.j2  (v2 + <audience> tier block + <output_schema>; user adds <critic_feedback>)
app/prompts/critic/v1/         the independent-auditor prompts
app/prompts/conversation_summary/v1/  the cumulative summarizer prompts
app/prompts/metadata_extraction/v1/  per-turn metadata extractor prompts
app/prompts/rag_reformulation/v1/  system.j2, user.j2 (transcript -> English search_query + structured brief)
app/prompts/rag_grounded_estimation/v1/  system.j2, user.j2 (<sources> + <project_brief>; optional <validation_feedback> on the retry)
streamlit_app.py               streaming client (SSE) for /estimate/stream
streamlit_app_estimation_api.py  JSON client for /estimate
streamlit_app_loader.py        four-tab client: typed /new-estimate + conversational /sessions + grounded RAG /v1/estimate/from-transcript (body in streamlit_rag_tab.py) + agentic estimate /v1/estimate/agent (body in streamlit_agent_tab.py) — the one compose runs
evals/                         golden-set harness: dataset.py, metrics.py, run.py (CLI), golden_dataset.json (16 cases)
evals/stress/                  Session-6 stress harness: scenarios.py, metrics.py, run.py, analyze.py, fixtures/build_pdfs.py, REPORT.md
tests/                         hermetic pytest suite (1210 passing today + 24 opt-in Postgres tests, no network, no .env); conftest.py + factories.py hold the fakes
specs/                         spec-driven decisions, numbered 001–023; README.md explains the convention. 020–023 are the Session 12 specs (Implemented)
MISSING-session{6..12}.md      gap analyses vs. the reference `ai-engineering/estimator` project, one per session (in docs/instrucctions-missing/)
Dockerfile                     python:3.14-slim; uv sync --frozen --no-install-project; one image serves both api and streamlit
docker-compose.yml             redis-stack:7.4.0-v0 + api + streamlit; repo bind-mounted at /srv/app
.streamlit/config.toml         Streamlit runOnSave (Streamlit reads only .streamlit/, never a root config.toml)
src/master_ai_engineering_lidr/__init__.py  uv_build package stub; its console script just prints hello and is NOT installed in the image
```

### RAG is two packages, on purpose

| Package | Owns | Lifecycle |
| --- | --- | --- |
| `app/embedding_pipeline/` | the **corpus**: chunk → embed → persist → `chunks` table | offline, batched, per document |
| `app/generation/rag/retrieval/` | the **query**: lexical + vector → RRF → rerank → `/v1/retrieval/search` | per request, milliseconds |

The edge is **one-way**: the query half imports `ChunkStore`/`OpenAIEmbedder` from the
corpus half; nothing there imports back. They meet at `ChunkStore` (data) and at
`RetrievedChunk` (the contract). `app/generation/rag/retrieval/README.md` is the
boundary note — read it before adding a module to either side. Splitting them was
spec 016's decision, not an accident of history.

A third layer sits on top, and it is a **consumer**, not a third half:
`app/generation/rag/*` (the modules beside `retrieval/`) turns a transcript into an
estimate by calling `retrieval.pipeline.retrieve` and taking `RetrievedChunk` as
input. It re-implements neither, and the retrieval half never imports it.
`app/generation/rag/schemas.py` keeps `EstimateFromTranscriptResponse.chunks` a
bare `list` precisely so the generation schemas do not import the retrieval ones.

## The estimation flows — do not confuse them

| Flow | Endpoint(s) | Prompt source | LLM call |
| --- | --- | --- | --- |
| Legacy `/estimate` | `POST /api/v1/estimate` | `llm_service.build_system_prompt()` + `app/context/examples.py`, built in code | `openai` SDK directly (`_call_deepseek`) — **no cache, no fallback, no ledger** |
| Legacy `/estimate/stream` | `POST /api/v1/estimate/stream` | the same `llm_service.build_system_prompt()` | `LLMWrapper.complete_stream()` (LiteLLM Router + fallback + cache) |
| Typed v1 | `POST /api/v1/new-estimate` | `render_estimation_prompt(request, version="v1")` → `app/prompts/estimation/v1/*.j2` | `LLMWrapper.complete()` (LiteLLM Router, fallback, cache) |
| Conversational | `POST /sessions/{id}/estimate` | `render_conversational_prompt(...)` → `app/prompts/estimation/v3/*.j2`; metadata via `app/sessions/heuristics.py` (LLM `metadata_extraction/v1/` only as fallback) | `LLMWrapper.complete_structured_chat()` (Instructor, no cache) |
| Conversational ACB | `POST /sessions/{id}/estimate-acb` | the same v3 prompt, re-rendered with `<critic_feedback>` on each Boss iteration | `LLMWrapper.complete_structured_chat()` for both actor and critic (`app/services/boss.py`) |
| Grounded estimate | `POST /v1/estimate/from-transcript` | `rag_reformulation/v1/*.j2` (transcript → query), then `rag_grounded_estimation/v1/*.j2` (query + `<sources>` → estimate with per-line `sources`) | `LLMWrapper.complete_structured()` twice — reformulate, generate — and a third time only when the citation retry fires; no cache |
| Agentic estimate (S12) | `POST /v1/estimate/agent` | `agentic_estimation/v1/{system,final_instruction}.j2` via `render_agent_prompt()` | **raw OpenAI Responses API**, not `LLMWrapper` (the deliberate exception, gotcha 91): `responses.create` per turn, then one terminal `responses.parse(text_format=AgentEstimate)` — **skipped** when a run retrieved no budget at all (gotcha 98); no cache, no fallback |

The typed and conversational flows use prompt **versioning**; the version is a
string at the call site (`PROMPT_VERSION = "v1"` in `app/routers/estimations.py`,
`conversational_prompt_version = "v3"` in `EstimationService`), so switching
templates is a string change, not a refactor (add `v3/` beside `v2/`).

`docker-compose.yml` runs `streamlit_app_loader.py`, a four-tab client: **Typed
estimation** (`/new-estimate`), **Conversational session** (`/sessions`),
**Grounded RAG (line citations)** (`/v1/estimate/from-transcript`, rendered by
`streamlit_rag_tab.py`) and **Agentic estimate (manual loop)**
(`/v1/estimate/agent`, rendered by `streamlit_agent_tab.py`; it renders the `STEP N`
trace and the token/cost line). The RAG tab also carries the Session-12 runtime
toggle panel (`GET/PUT /api/v1/config/retrieval`). The other clients are run by hand.

**Retrieval is no longer a dead end.** The grounded-estimate flow consumes it:
`orchestrator.estimate_from_transcript` calls `retrieval.pipeline.retrieve` and
turns the chunks into an estimate, which is what the `POST /v1/estimate/*` routes
mount. `/v1/retrieval/search` is still its own endpoint and still returns evidence
without a conclusion. The four configurations (vector/hybrid × rerank on/off) are
measured in `session10_report.md` and, on this 60-chunk corpus, hybrid and
reranking showed no precision gain (see gotchas 73–80 before changing anything in
`app/generation/rag/retrieval/`).

## Endpoints

- `POST /api/v1/estimate` — `{transcription}` (≥50 chars) → `{estimation, model, provider, usage}`. Upstream failure → **500** (`llm_service` raises `LLMServiceError`, the router maps it to 500, unlike the 502 elsewhere). DeepSeek only.
- `POST /api/v1/estimate/stream` — same body, plus optional `model` / `max_tokens` → SSE: `token` frames, one `usage` frame, `done`; errors as an `error` frame
- `POST /api/v1/new-estimate` — typed body → `{text, prompt_version, cache_hit, usage}`; 422 on a bad field, **502** on upstream failure
- `GET /api/v1/usage` — running totals for this process
- `POST /sessions` — create a session → **201** `{session_id}`
- `POST /sessions/{session_id}/estimate` — multipart form (transcript 20–80k chars + optional PDF/DOCX + optional `tier`) → `StructuredEstimationResponse` (with `observation`); 404 unknown session, 400 input guardrail, 415 unsupported attachment, 422 unreadable attachment / bad form field, 502 upstream
- `POST /sessions/{session_id}/estimate-acb` — same contract, run through the Actor-Critic-Boss loop → `ACBResponse` (structured response + `acb: BossTrace`)
- `GET /sessions/{session_id}` — session metadata + history length + `anchors_count`, `summary_chars`, `last_resolved_tier`, `last_tier_rule`, and the memory itself (`summary` text + `anchor_texts`)
- `POST /embeddings/ingest` — one document per request: `{source_path, document_type, content: <Budget>, pseudonymize?: bool}` → `{document_id, chunks_created, embedding_dimension, ingestion_time_ms, entities_pseudonymized}`. `pseudonymize` (default `false`, strict boolean) rewrites each chunk's text through the PII pseudonymizer before embedding; `503` if it is set and no pseudonymizer is wired. Persists the document and its chunks in one transaction. Duplicate `source_path` → **409** with a top-level `{"detail": "Document already ingested", "document_id": N}`. 422 on validation, 500 generic when there is no OpenAI key, `DATABASE_URL` is not Postgres, or `EMBEDDING_MODEL` is not the 1536-dim model. **Prefix**: `/embeddings`, not `/api/v1`
- `POST /embeddings/compare` — `{budgets, queries, strategies, top_k}` → `{stats_per_strategy, queries_per_strategy}`. Runs the eight chunkers over the same corpus and returns token stats plus top-k cosine per query. **Persists nothing.** 400 unknown strategy, 500 when a strategy's provider key is missing, 422 on the body. The three paid strategies (`semantic`, `propositional`, `contextual_retrieval`) bill during *ingestion*
- `POST /v1/retrieval/search` — `{query 1–20,000, top_k 1–50 (10), recall_k 1–200 (50), search_mode "vector"|"hybrid", rerank bool, rrf_k 1–200, distance_threshold 0–2}` → `{chunks[{chunk_id, document_id, budget_id, component_id, chunk_type, content, sector, project_year, estimated_hours, distance, rank, source}], search_mode, rerank, candidates_evaluated, search_time_ms, low_confidence}`. `estimated_hours` is `null` when the chunk recorded none (Session 12, gotcha 90). The four configurations are vector/hybrid × rerank on/off; defaults come from `RETRIEVAL_SEARCH_MODE`/`RERANKER_ENABLED`. `distance` is **null** for lexical-only hits (`source: "lexical"`), never a sentinel. **502** `"Reranking service is unavailable. Please retry later."` when a requested rerank fails — fail-closed, never a silent fallback to recall order. 500 when the embedder/store is unwired, 422 on bounds. No auth. **Prefix**: unversioned retrieval surface; `/search` was retired here in Session 10
- `POST /v1/estimate/from-transcript` — `{transcript 100–50,000, idempotency_key? (≤128), top_k 1–50 (default 5), rerank bool|null, search_mode "vector"|"hybrid"|null}` → `{estimate, query, chunks, retrieved, cached, validation_retries (0 or 1), pipeline_ms, citation_report}`. Chain: idempotency lookup → reformulate → retrieve (with `RETRIEVAL_DISTANCE_THRESHOLD`) → assemble → generate → `verify_citations` (one corrective retry naming the dangling ids) → store. **502** for `ReformulationError`, `GenerationError` and `CitationValidationError`, each with its own `public_message`; **422** for `ContextAssemblyError`; **500** generic with no exception text — including an unwired embedder or store, because `RetrievalUnavailable` is not a `ChainError`. Nothing above the distance floor → **200** with `grounded=false`, `citations=[]`, `confidence_pct=0`, an all-zero `citation_report` and no generation call. A keyed replay → **200** with `cached=true` and the stored `pipeline_ms`. No auth
- `POST /v1/estimate/stages/reformulate` — `{transcript}` → `{stage, latency_ms, query}`; **502** only for a transcript that is blank after cleaning
- `POST /v1/estimate/stages/retrieve` — exactly one of `{query 1–20,000}` or `{estimation_query}`, plus `top_k 1–50`, `search_mode`, `rerank`, `rrf_k 1–1,000`, `distance_threshold 0–2` → `{stage, latency_ms, result, chunks}`; **502** when a requested rerank fails, **500** when retrieval is unwired
- `POST /v1/estimate/stages/assemble` — `{chunks[≥1], max_tokens (default 3,000)}` → `{stage, latency_ms, context, sources}`; **422** `ContextAssemblyError`
- `POST /v1/estimate/stages/generate` — `{query, context (≤200,000), source_ids[], model_override}` → `{stage, latency_ms, estimate}`; **502** on a provider failure. Deliberately does **not** validate citations
- `POST /v1/estimate/stages/verify` — Session 12. `{estimate, kept_chunks[], use_judge}` → `HallucinationReport{total_lines, grounded_lines, degraded_lines, insufficient_lines, lines[]}`; **502** on a judge failure. `use_judge=false` runs only the free deterministic anchor. Where `/generate` returns referential grounding, this returns semantic grounding
- `POST /v1/estimate/agent` — Session 12. `{transcript 100–50,000, max_iterations 1–50 (10), top_k?, model?}` → `{estimate, trace, iterations, stopped_reason, usage, message}`; **422** on a bad field or a model outside the allow-list, **503** without `OPENAI_API_KEY`, **502** on a provider failure (generic body). An estimate is only produced when at least one `search_budgets` call returned a historical item; otherwise `estimate` is `null`, `stopped_reason` is `out_of_scope` and `message` states why and what to resend — a **200**, not an error (gotcha 98). The agent drives the raw Responses API; the route prices `usage` through `MODEL_COSTS`. `top_k` is accepted but **not** threaded into `search_budgets`, which uses `AGENT_SEARCH_TOP_K`
- `POST /embeddings/index/runs` — Session 12. `{documents[1–200], document_type, chunk_type}` → **202** `{job_id, documents_total, status}`; **500** without the ingest service, **422** over 200 documents
- `GET /embeddings/index/jobs/{job_id}` — run status + documents processed; **404** if unknown
- `GET /embeddings/index/stats` — `{collections[{collection, documents, chunks, hnsw_indexed}], total_chunks}` (one `budget` collection); **500** when the store is unwired
- `GET /api/v1/config/retrieval` / `PUT` — Session 12 runtime toggles (Redis-backed, `Settings` fallback); **422** on an unknown key or an out-of-range number
- `POST /api/v1/ingestion/runs` — `{source_name}` → **202** `{job_id, source_name, status}`; unknown source → 404, `review`/`exclude` source → 400
- `GET /api/v1/ingestion/jobs/{job_id}` — job status, document count, error, timestamps; 404 if unknown
- `GET /health`, `GET /docs`, `GET /redoc`

## Run and verify

```shell
uv sync                                   # .venv from uv.lock
uv run pytest -q                          # the whole suite (fast: ~10s)
uv run uvicorn app.main:app --reload      # API on :8000
uv run streamlit run streamlit_app_loader.py

# Evals / stress (real LLM calls — run against a live API, not in the pytest suite)
uv run python -m evals.run --mode actor   # golden set, in-process; --mode acb for the Boss loop
uv run python -m evals.stress.fixtures.build_pdfs   # build the 5/20/50/100 KB PDFs once
uv run python -m evals.stress.run --http http://localhost:8000   # writes evals/stress/results.csv
uv run python evals/stress/analyze.py             # regenerate the REPORT.md tables from the CSV

docker compose up -d                      # redis + api + streamlit
docker compose exec api pytest -q         # same suite, container's Python
docker compose logs -f api                # structlog output
docker compose restart api

# Session 12 — the agent (real OpenAI calls; needs OPENAI_API_KEY, Postgres + corpus)
docker compose exec api uv run python scripts/run_agent_s12.py \
    exercises/session-12/sample_transcript_complex.txt --model gpt-5-mini --effort medium \
    --out exercises/session-12/example_trace_complex.txt

# Mutation gate (native Windows cannot run mutmut — gotcha 79)
docker compose exec api sh -c "cd /srv/app && rm -rf mutants && uv run mutmut run"
```

A `.env` with at least one provider key is mandatory — `Settings` raises otherwise.

## Conventions

- **Every route declares `response_model=<the Response schema>`.** Declaring the
  *request* model as `response_model` is not a type error, it is a runtime 500 on
  every successful call (spec 004). FastAPI validates the returned object against it.
- **Usage has one shape**: `{input_tokens, output_tokens, total_tokens, cost_usd}`
  (`TokenUsage`). Token counts and cost are always *responses*, never request fields.
- **Free text and structured answers are different schemas.** `EstimationResponse`
  (`{text, prompt_version, cache_hit, usage}`) is the `/new-estimate` free-text reply;
  `StructuredEstimationResponse` (`{result, prompt_version, cache_hit}`) carries the
  validated `EstimationResult`. Never add a required field to one to serve the other
  flow — that is exactly what broke `/new-estimate` (spec 007).
- **Two schema modules reuse the names `EstimationRequest` / `EstimationResponse`.**
  `app/schemas/estimation_schema.py` holds the transcription shapes
  (`EstimationRequest{transcription}`, `EstimationResponse{estimation, model, provider, usage}`,
  `StreamEstimationRequest`, `TokenUsage`); `app/schemas/new_estimation_schema.py` holds
  the typed shapes (`EstimationRequest{description, project_type, detail_level, output_format}`
  and the free-text `EstimationResponse{text, prompt_version, cache_hit, usage}`). The
  router imports the typed pair as `NewEstimationRequest` / `NewEstimationResponse` to
  disambiguate. Check which module a name came from before editing it.
- **Prompt versioning**: templates on disk under `app/prompts/<use_case>/<version>/`,
  rendered by `render_estimation_prompt`; never f-string a prompt together.
- **Schemas in `app/schemas/`, side effects in `app/services/`, HTTP in `app/routers/`.**
- **Tests are hermetic**: `Settings(_env_file=None)`, `openai.OpenAI` replaced by
  `tests/factories.FakeLLM`, and `app.dependency_overrides` for the wrapper and the
  ledger. Never let a test reach a provider or the real cache.
- **Cache-hit costs nothing**: any spend figure must be the *actual* spend, not what a
  cold run would have cost.
- **The conversational pipeline is tier → prompt → LLM → guardrail → append →
  compress → metadata → observation.** Trimming the window is `CompressionPolicy`'s
  job, not `ConversationHistory.append()`'s; anchors and the rolling summary are what
  keep an early commitment alive past the window.
- **The ACB loop persists only the final result.** No matter how many actor drafts the
  Boss runs, the session gets exactly one user/assistant turn (see
  `tests/test_sessions_acb.py`).
- Write a spec in `specs/` for anything larger than a bug fix; see `specs/README.md`.
- **A change is not done until its documentation is.** Walk `rules/closeout.md`
  before the last commit: `README.md`, `AGENTS.md` (Layout, Endpoints, flow table,
  gotchas), `docs/`, `rules/`, the folder indexes and the spec's status. A deleted
  route, module or constant must vanish from every document in the same change.

## Gotchas that have already bitten

1. **`cache_hit` means different things per flow.** `/new-estimate` reports the cached
   token counts with `cost_usd = 0.0` (an identical prompt tokenises identically; the
   replay was not billed). The **streaming** path reports *all zeros*, tokens included
   (`_usage_event(model, None)`). Both are deliberate; don't "fix" one into the other.
2. **The usage ledger is process-local** (`app/services/usage_ledger.py`). It is wiped
   by an API restart *and* by every uvicorn `--reload`, i.e. every code save in dev.
   Only `/new-estimate` records into it. Redis is the upgrade path (spec 006).
3. **`/new-estimate` caps output at 4000 tokens, not `MAX_OUTPUT_TOKENS` (8000).** It
   calls `wrapper.complete()` without `max_tokens`, so the signature default (4000)
   applies. The streaming path uses `Settings.MAX_OUTPUT_TOKENS`. Legacy `/estimate`
   uses a third, hard-coded `MAX_TOKENS = 8000` in `llm_service.py`, independent of
   `Settings`. Three caps, none of them aligned. Unresolved.
4. **Windows/OneDrive bind mounts lag.** A file can be correct on the host and inside
   the container while the *running process* still serves the old module — the reload
   can fire before the content lands. Symptom: `/openapi.json` shows the old schema.
   Fix: `docker compose restart api`. Confirm with
   `docker compose exec -T api sha256sum /srv/app/<path>` against `Get-FileHash` on the host.
5. **Keyword assertions on the system prompt must ignore `<examples>`.** The examples
   block is shared by every variant and its tables contain `confidence_pct` and
   `duration_weeks`, so a whole-prompt assertion passes for the wrong reason. Use
   `instructions_only()` from `tests/test_estimation_v1.py`.
6. **Two pricing tables, two roundings, one product.** `llm_service.cost_llm` keeps its
   own `PRICING` (deepseek-flash only) and rounds to **4** decimals, so
   `POST /estimate` reports `cost_usd: 0.0008`. `llm_wrapper._estimate_cost` keeps
   `MODEL_COSTS` (six models) and rounds to **6**, so streaming and `/new-estimate`
   report `0.000797`. Each has a test asserting its own number, so a change to one looks
   like a local fix and breaks the other. Rounding the wrapper's to 4 was tried and
   reverted on 2026-09-27: at 4 dp any call cheaper than ~$0.00005 reads as `$0.0000`
   and vanishes from the totals. Display precision belongs in the client (`format_cost`
   in `streamlit_app_loader.py`), never in the pricing. Unifying the two tables is
   outstanding — see spec 001's follow-ups. A provider echoes back a **dated**
   snapshot id (`gpt-4o-mini-2024-07-18`), so `_estimate_cost` retries the lookup on
   the undated alias; without that, every fallback call was billed by OpenAI and
   reported as `$0.00`.
7. `ESTIMATOR_API_BASE_URL` is read by the Streamlit apps directly via `getenv` — it is
   **not** part of `Settings`. Compose sets it to `http://api:8000`; it defaults to
   `http://localhost:8000`.
8. `EstimationCache.make_key` hashes the system prompt, user message and generation
   knobs into `estimation:v2:<sha256>`. Changing `thinking_budget`, `max_tokens`, the
   model or any template text silently invalidates every entry — which is the intended
   behaviour, not a bug. Bump the `v2` prefix only when the *stored payload shape* changes.
9. **Two surfaces have no automated coverage**: `EstimationCache` — the suite never
   reaches Redis, and the graceful-degradation path has never been exercised at all —
   and `LLMWrapper.complete_stream`, since the endpoint tests inject a fake wrapper.
   Both are written down in specs 003 and 002. Change either and you verify by hand.
10. **Sessions are process-local** (`app/dependencies.get_session_store`, an
    `lru_cache`d `SessionStore`). An API restart wipes them and a second uvicorn worker
    forks them. Only `/sessions/*` touches the store.
11. **The semantic cache needs Redis Stack, not vanilla `redis:7-alpine`.**
    `EstimationSemanticCache` checks `module_list()` for RediSearch and sets
    `available = False` when it is absent (or Redis is unreachable), turning
    `lookup`/`store` into no-ops. The dependency does that check **before** building
    the OpenAI vectorizer (which probes the embedding model at construction), so a
    vanilla Redis fails fast instead of blocking the first request on the network.
    Compose ships `redis/redis-stack:7.4.0-v0`, so RediSearch is present and the
    semantic cache *can* activate — but only when `OPENAI_API_KEY` is set (the
    vectorizer needs embeddings). Without that key `get_semantic_cache` returns None
    and the cache stays a no-op. The unwired `EstimationService.estimate` is the only
    caller, so no live endpoint uses it yet.
12. **`EstimationService.estimate` is not wired to a route.** `/new-estimate` calls
    `LLMWrapper.complete()` directly, so the Session-4 cached pipeline is only reached
    from tests. Wire it or delete it — spec 007 lists it as a follow-up.
13. **Metadata refresh is a heuristic first, an LLM call only as fallback.**
    `app/sessions/heuristics.py` extracts the project name/team/tech/scope with no
    billed call; the narrow LLM extractor in `app/sessions/metadata_extractor.py`
    runs only when the heuristic finds no structured facts for the turn (disable with
    `METADATA_LLM_FALLBACK=false`). The system prompt is never stored in history —
    `ConversationHistory.to_messages(system_prompt=…)` regenerates and prepends it.
14. **DeepSeek structured calls must force thinking off.** Instructor sends
    `tool_choice`, and DeepSeek rejects it while thinking is on ("Thinking mode does
    not support this tool_choice"). `_thinking_off_extra_body` centralises the
    switch; both the text (`_build_call_kwargs`) and structured
    (`complete_structured_chat`) paths use it. Forgetting it on a new call path is a
    502 with `InstructorRetryException`.
15. **One API key per provider; model overrides use their own.** `_api_key_for`
    routes `gpt-*`/`o1`/`o3` to `OPENAI_API_KEY`, `claude*` to `ANTHROPIC_API_KEY`,
    and `deepseek*` to `DEEPSEEK_API_KEY` (falling back to the OpenAI slot). Sending
    the DeepSeek key to an OpenAI model is an auth error, not a fallback — the
    `gpt-4o-mini` metadata extractor did exactly that once. The LiteLLM fallback
    deployment is `gpt-4o-mini` (`DEFAULT_FALLBACK_MODEL`), so it needs
    `OPENAI_API_KEY`; it replaced `claude-haiku-4-5-20251001` on 2026-11-15. The
    clients' sidebars import that constant — do not reintroduce a literal there,
    which is how the UI once advertised a model the API was not using.
16. **Legacy `/estimate` never touches Redis, the ledger or the fallback.** Only
    `/estimate/stream` and `/new-estimate` go through `LLMWrapper` (hence
    `EstimationCache` and the usage ledger). `llm_service.generate_estimation` calls
    DeepSeek directly, so posting the same transcription to `/estimate` twice is billed
    twice, records nothing in `GET /api/v1/usage`, and gets no provider fallback. Any
    spend or cache-hit claim is about the other two flows, never `/estimate`.
17. **Two cache-key builders both emit `estimation:v2:<sha256>`.**
    `EstimationCache.make_key` hashes the rendered system prompt + user message +
    generation knobs (both wrapper paths); `_exact_cache_key` in
    `app/services/estimation.py` hashes the typed request fields + `prompt_version` +
    model (the unwired Session-4 service). The payloads differ, so digests never
    collide — but `/new-estimate` and `EstimationService.estimate` will NOT share a
    cache entry for the same typed request, and the shared `v2` prefix is bumped in two
    places' worth of meaning.
18. **The legacy prompt is in EUR but its examples are in USD.**
    `llm_service.build_system_prompt` says "developer rate of approximately 62.50
    EUR/hour" and "Total cost in EUR", yet every reference table in
    `app/context/examples.py` is headed "Cost (USD)" with six-figure USD totals. The
    typed/conversational examples (`app/prompts/estimation/v1/examples.j2`) use
    `cost_eur`. Unresolved — fix the legacy examples or drop the currency claim.
19. **`llm_wrapper.py`'s module docstring is stale.** It claims "the blocking
    `complete()` path was removed as dead code", but `LLMWrapper.complete()` is exactly
    what `/new-estimate` calls (and `complete_stream()` is what the streaming route
    calls). Trust the code, not that paragraph.
20. **Input moderation fails open.** `_check_moderation` in `app/guardrails/input.py`
    catches any exception (network, auth, rate limit) and returns after logging
    `moderation_call_failed`; only the regex layers (prompt injection, PII) are
    unconditional. With no `OPENAI_API_KEY` — or during an OpenAI outage — moderation is
    silently skipped, not a 400. Deliberate (a broken moderation call must not block
    estimations), but do not claim the guardrail always runs.
21. **The semantic-cache index pins `dims: 1536`.** `_INDEX_SCHEMA` in
    `app/services/semantic_cache.py` hard-codes 1536 (`text-embedding-3-small`) and
    never derives it from `EMBEDDING_MODEL`; pointing that setting at a different-width
    model makes the index unusable. This is now live on the compose stack (Redis
    Stack + an `OPENAI_API_KEY`), not merely a hypothetical.
22. **`ConversationHistory.append()` does NOT trim.** Trimming moved into
    `CompressionPolicy` so it can see — and route — the evicted pairs. Calling
    `append` in a loop grows `messages` without bound until `apply_compression` runs;
    `_trim()` still exists as the plain-window helper for callers that only want the
    invariant. `tests/test_sessions_models.py` pins both behaviours.
23. **The conversational path gets one turn per request, even under ACB.**
    `estimate_with_acb` appends only the Boss-approved draft; the intermediate actor
    drafts never touch the session. A test asserts exactly one user/assistant pair.
24. **`TurnObservation.tokens_in/out` and `cost_usd` are real here.**
    `LLMWrapper.complete_structured_chat` uses Instructor's
    `create_with_completion` to reach the raw provider response and read its `usage`
    (falling back to `create` on an older Instructor). The reference project left these
    at zero; ours does not. Fakes in tests must still answer by `response_model`
    (including the summarizer's private `_SummaryEnvelope`).
25. **The eval and stress harnesses are CLIs, not pytest.**
    `uv run python -m evals.run --mode actor|acb [--limit N] [--http URL]` scores the
    golden set; `uv run python -m evals.stress.run --http …` writes `results.csv`.
    `evals/stress/fixtures/build_pdfs.py` needs `fpdf2` (a declared dependency) and
    must be run once before a size > 0 stress run. Their artifacts are gitignored.
26. **`MAX_ATTACHMENT_CHARS` is 60_000** (raised from 20_000 in spec 009) so the
    stress corpus's 50 KB point sits just under the cap and its 100 KB point
    truncates. The extracted-text cap is what the size curve actually measures.
27. **Auxiliary LLM calls fall back to `AUX_FALLBACK_MODEL`.** The metadata
    extractor, summariser, critic and anchor classifier default to an OpenAI model;
    when that provider fails (no credits / quota), `complete_structured_chat` — but
    only for calls that pass `model_override` — retries once on the fallback
    (default `deepseek/deepseek-flash`). The main estimation call passes no override
    and is never re-routed. Without a working aux provider the summary stays empty and
    the critic returns `accept` at confidence 0, silently.
28. **`GET /sessions/{id}` returns the memory text, not just its size.** `summary`
    and `anchor_texts` were added so the stress exercise's `MemoryDriftMetric` can
    search what the session actually remembers. It is a debug endpoint, so the full
    text is acceptable.
29. **`/embeddings/ingest` sits outside `/api/v1` on purpose.** The Session-7 brief
    mandates that exact path, so the route is `/embeddings/ingest` while the rest of
    the estimation surface is `/api/v1/...`. Do not "fix" it into the versioned
    namespace; the grader and the live session call the documented path.
30. **The embedding endpoint needs `OPENAI_API_KEY`.** The service is otherwise
    DeepSeek-first, so a deployment without an OpenAI key serves every other flow
    and returns a generic 500 (`"Embedding service is not available."`) here. The
    reason is logged; the response never carries it.
31. **Embedding cost has its own constant.** `embedder.PRICE_PER_MILLION_TOKENS_USD
    = 0.02` is separate from `llm_wrapper.MODEL_COSTS` (chat completions). Do not
    merge them; the units and the models differ.
32. **`token_count` is exact only for the OpenAI `text-embedding-3-*` tokenizer.**
    `chunker.TOKENIZER_MODEL` is pinned; changing `EMBEDDING_MODEL` to another
    provider makes the counts indicative, not exact.
33. **`tiktoken` resolves its encoding lazily, on purpose.** `chunker._encoding()`
    is `lru_cache`d and called per chunk, so importing the module never touches the
    network. In a clean container or CI the first call downloads the BPE file once.
    A module-level `encoding_for_model(...)` would make test collection depend on
    that download.
34. **The embedding pipeline persists in Postgres, in one transaction.**
    `POST /embeddings/ingest` writes a `documents` row plus its `chunks`; an
    embedder failure rolls the whole thing back — no orphan document. It still
    touches no Redis key and records nothing in the usage ledger, so embedding
    spend never appears in `GET /api/v1/usage`.
35. **The embedding API can return fewer vectors than it was given.** The reference
    `zip`ped silently and dropped chunks; `embedder.embed_many` raises
    `EmbeddingCountMismatchError` instead, because attaching vectors by position
    after a short response would silently mislabel every later chunk.
36. **`app.persistence.database._LOCK` is an `RLock` on purpose.**
    `get_session_factory` holds it while calling `get_engine`, which acquires it
    again. With a plain `threading.Lock` the first HTTP request that builds a
    session factory deadlocks forever — while a direct `get_engine` call works
    fine, which is why every unit test passed. Do not "simplify" it back; the
    regression test has a 10 s join timeout so a revert fails instead of hanging.
37. **Ingestion persists jobs and pseudonym mappings, not documents.** A completed
    run records a count in `ingestion_jobs`; the parsed `Document`s are discarded.
    Retrieval needs a document table, which is a later phase. Quarantined and
    discarded records never reach the document stream at all.
38. **Cleaning only runs for JSON sources.** `ingest_source` calls the cleaner when
    the format is `json` and the parser retained a raw record. TXT sources are parsed
    and pseudonymized, never validated as records — there is no TXT schema.
39. **A `has_pii` source fails closed without a pseudonymizer.** The orchestrator
    raises `PseudonymizationRequired` rather than emit plaintext. Tests inject a
    stub; the router injects the real one.
40. **The Spanish spaCy model is a pinned dependency, not a download step.**
    `es-core-news-md @ https://github.com/explosion/spacy-models/…/es_core_news_md-3.8.0-py3-none-any.whl`
    is declared in `pyproject.toml`, so `uv sync` and the image build install it.
    It is 40 MB and resolves from GitHub releases, not PyPI. Without it Presidio
    misses Hispanic names and `PII_ANALYZER_MODE=auto` degrades to the regex
    fallback (emails, `BUDGET_ID`, `CLIENT_CODE` — **no `PERSON`**). Set the mode
    to `presidio` to fail closed instead of degrading.
41. **Ingestion error bodies are flat, not nested under `detail`.**
    `{"reason": "unknown_source"}` and friends come from explicit `JSONResponse`
    calls, because spec 011 promises that shape. The estimation routers use
    FastAPI's default `{"detail": ...}`. Both are deliberate.
42. **The ingestion run is a BackgroundTask, so its failure is invisible to the
    caller.** The request has already returned 202. The job row becomes `failed`
    with a truncated message (up to 2048 chars of exception text — an
    operator-facing path leak that is accepted residual risk).
43. **`DATABASE_URL` defaults to SQLite at `var/estimator.db`.** Compose overrides
    it with Postgres; `var/` is gitignored. The SQL uses portable SQLAlchemy
    constructs (`Uuid`, `DateTime(timezone=True)`, select-then-insert), so no
    `pg_insert` or `postgresql.UUID` is involved — that is what lets the suite run
    without a database.
44. **Two budget formats exist and are not interchangeable.**
    `data/budgets_sample.json` (`client_metadata`, `components`) feeds the
    embedding pipeline; `data/seed/budgets/*.json` (`client_name`, `total_amount`,
    `phases`) feeds ingestion. Never pass one to the other's parser.
45. **PII redaction uses an explicit entity allow-list.**
    `pseudonymizer.DEFAULT_ENTITIES` is `PERSON`, `EMAIL_ADDRESS`,
    `PHONE_NUMBER`, `LOCATION`, `BUDGET_ID`, `CLIENT_CODE`. Presidio's Spanish
    NER also emits `DATE_TIME` (0.60 on `2024-02-14`) and `URL`; redacting those
    replaced signed dates and amounts with `REDACTED-…` — data loss dressed as
    privacy. The list is enforced twice: passed to the analyzer *and* applied to
    the returned spans, so an analyzer that ignores the filter cannot cause it.
46. **Span selection is `(start, -score, -length)`, not `(start, -end)`.**
    Presidio tags short all-caps identifiers as `PERSON` as well
    (`CLI-0078` → `CLIENT_CODE` 0.95 and `PERSON` 0.85). Ordering by position
    alone made the winner depend on the analyzer's output order, so a person
    pseudonym could overwrite a client code. The specific recognizer must win,
    deterministically.
47. **`TEST_DATABASE_URL` replays the repository tests on a real database.**
    The default suite is SQLite and needs no service; set
    `TEST_DATABASE_URL=postgresql+psycopg://estimator:estimator@localhost:5433/estimator`
    to run `tests/test_ingestion_persistence.py` against Postgres, and the
    `postgres`-marked `tests/test_ingestion_postgres.py` only runs when it is
    set. The SQLite run alone cannot catch a dialect assumption.
48. **Compose runs migrations on boot.** The `api` command is
    `alembic upgrade head && uvicorn …`, so a schema error surfaces as a
    container that never becomes healthy rather than a 500 on first request.

49. **The vector tables live on their own declarative base.** `RagBase` in
    `app/embedding_pipeline/store/models.py`, not `app.persistence.models.Base`.
    The ingestion tests build a temp SQLite database with
    `Base.metadata.create_all()`; a `Vector` column there raises `CompileError`.
    `tests/test_rag_store_models.py` asserts `Base.metadata` has no vector column.
50. **`0002_rag_pgvector` returns early on a non-Postgres connection.** A host
    `alembic upgrade head` against SQLite creates only the ingestion tables.
    `alembic check` on SQLite reports a diff — expected, not a bug.
51. **`documents.source_path` is unique.** The application check produces the
    friendly 409; the unique index is the guarantee under concurrency. An
    `IntegrityError` is re-read in a fresh session and mapped to the same 409.
52. **`vector(1536)` is hard-coded.** `EMBEDDING_DIMENSIONS` is the single source
    of truth, and `/embeddings/ingest` + `/v1/retrieval/search` are disabled
    (generic 500) when `EMBEDDING_MODEL` is not `text-embedding-3-small`. A
    mismatched provider response is refused before the write.
53. **The vector index is HNSW, and the operator class is load-bearing.**
    `ix_chunks_embedding_hnsw` uses `vector_cosine_ops` (m = 16,
    ef_construction = 128) to match the `<=>` in `ChunkStore.search`. Any other
    operator class makes the planner ignore the index **silently**. `ef_search`
    is query-time: `ChunkStore.search` issues `SET LOCAL hnsw.ef_search = 40`
    inside the session's transaction, so it never leaks to the next request on a
    pooled connection. At the 60-chunk sample size the planner still prefers a
    sequential scan — that is cost-based, not a broken index; force it with
    `SET enable_seqscan = off` to see the index scan.
54. **Two database stacks, one URL.** The async engine derives `+asyncpg` from
    `DATABASE_URL`; handing the `+psycopg` URL to `create_async_engine` fails.
    Both engines are lazy and cached per URL — importing
    `app.persistence.database` opens nothing.
55. **`/search` no longer exists; its replacement is versioned.** The Session-8
    brief mandated the unversioned path, and Session 10 retired it: `POST
    /v1/retrieval/search` is the only retrieval route. `/embeddings/ingest` stays
    unversioned for the same Session-7/8 mandate — do not move it under
    `/api/v1`, and do not resurrect `/search` as a second path.
56. **`metadata_` is the Python attribute; the column is `"metadata"`.** SQLAlchemy
    reserves `metadata` on declarative models.
57. **The default test suite never reaches Postgres.** The RAG integration tests
    are marked `postgres` and skip without `TEST_DATABASE_URL`; they use
    `NullPool` because `asyncio.run` creates a fresh event loop per operation.
58. **`scripts/query_examples.py` must reach `http://api:8000` inside
    `docker compose run`.** A one-shot container cannot see the API on `localhost`.

59. **`/embeddings/compare` is analysis, not ingest.** It persists nothing, touches
    no cache and writes no ledger row. Do not route it through
    `RagIngestService`.
60. **Two chunking strategies cost real money during ingestion.** `propositional`
    (one LLM call per component) and `contextual_retrieval` (one Claude call per
    component, parent document prompt-cached) bill before a single query runs;
    `semantic` embeds the corpus once. On 17 budgets that is ~$0.0075 and ~$0.14
    respectively. `--strategies all` runs them.
61. **The comparator chunks each strategy once and memoizes.** Asking for both
    stats and top-k must not double the LLM calls; the memo is keyed on the
    `budgets` list identity.
62. **`app.embedding_pipeline.chunker` is a re-export, not the implementation.**
    The structural chunker lives in `chunking/structural.py`; the old path stays
    for the ingest service and the Session-7 tests. Its text template, metadata
    keys and `chunk_id` are frozen — `tests/test_chunking_strategies.py` pins them.
63. **`sentence_window` needs NLTK `punkt_tab`.** Missing data raises a
    `RuntimeError` with the exact download command instead of an opaque
    `LookupError`. Tests stub the tokenizer; the default suite never downloads.
64. **`langchain-experimental` is sunset upstream.** It still works and still
    ships `SemanticChunker`, but expect it to move or disappear; the strategy is
    isolated in one module so that is a one-file change.
65. **`--models` (Matryoshka 1536 vs 768) is wired but not used for the store.**
    The pgvector column is `vector(1536)`, so a trimmed vector cannot be
    persisted; the flag exists for the in-memory comparison only.
66. **A missing provider key makes a strategy "not run", not a crash.** The CLI
    records it in the report's *Strategies not run* table; the HTTP route returns
    500 for the whole request instead.

67. **`pseudonymize` is opt-in and changes the stored text.** Turning it on
    rewrites chunk text before embedding, so embeddings and search distances for
    that document no longer match a corpus ingested without it. It is off by
    default for exactly that reason. `chunk_id` and `metadata` are untouched, so
    traceability survives.
68. **Pseudonymization fails closed on the ingest path.** Flag set and no
    pseudonymizer configured → `PseudonymizationUnavailable` → **503**, nothing
    written. Any analyzer error → 500 and rollback. It never degrades to storing
    plaintext; `tests/test_embedding_pseudonymization.py` pins both.
69. **Pseudonyms are stable without a durable mapping store.** The Faker
    generator is seeded from the HMAC of the value, so the same (salt, value)
    pair yields the same pseudonym in any process. The in-memory store therefore
    does not break consistency — but it does mean the mapping is not auditable.
    Wire `PostgresMappingStore` in `get_pseudonymizer` if you need Art. 17
    `forget` to work per value.

70. **`SearchRequest.query` accepts 20,000 characters, not 2,000.** Raised in
    Session 9 because a raw meeting transcript is a legitimate query and the
    probe transcripts are 1,975–2,854 characters; the old bound returned 422
    (`string_too_long`) before any embedding happened. 20,000 chars is ~6,200
    tokens, still under `text-embedding-3-small`'s 8,191-token limit, and it is
    still a bound: the endpoint is unauthenticated and every call is billed. The
    three transcripts are pinned as valid requests in
    `tests/test_embedding_schemas.py` and `tests/test_search_endpoint.py`.
71. **`examples/trace_s09.py` is a manual client, never a pytest case.** It
    needs a live Postgres (the vector store) and a real `OPENAI_API_KEY`, and it
    embeds a whole transcript (a billed call). Run it with
    `uv run --env-file .env python examples/trace_s09.py <transcript>`; inside the
    stack use `docker compose exec api python examples/trace_s09.py <transcript>`.
    `--dry-run` reports the resolved configuration with no network call. It adds
    no behaviour to the service, and the Session-9 brief forbids it from growing
    any (no reformulation, no reranking, no threshold).
72. **The trace's findings live in `arquitectura-actual.md`, and the retrieval it
    critiques is unchanged.** Do not "fix" the five flaws it names while doing
    unrelated work: query understanding, budget-level aggregation, a relevance
    threshold, parent-hour rollup, grounded generation and citation validation
    are the next sessions' specs, not maintenance. In particular,
    `documents.metadata` still does not persist `total_estimated_hours`.

73. **The full-text config must match the generated column, and it is not a
    setting.** `FTS_REGCONFIG = "english"` lives in
    `app/embedding_pipeline/store/repository.py` and the same literal is frozen in
    migration `0004_rag_fts`. If they diverge, Postgres still returns rows — with
    the GIN index unused and the matching silently wrong. Making it a `Settings`
    field was tried and rejected for exactly this reason: an `.env` value could
    drift from a stored column. `tests/test_fts_regconfig.py` parses the migration
    and compares all three homes.
74. **The reranker must never be imported by a hermetic test.** `sentence_transformers`
    (and torch) are imported *inside* `CrossEncoderReranker._ensure_loaded`, under a
    lock, on first use. Importing the module is free; a test that imports torch
    would add seconds and a 120 MB download to the suite. Two tests enforce it,
    including a subprocess check on `sys.modules`. Inject a fake reranker into
    `retrieve(..., reranker=...)` instead.
75. **`RetrievedChunk.distance` is `None` for lexical-only hits — never a sentinel.**
    The reference implementation used `1.0` as a "no distance" marker, which made two
    different meanings share one field. Ours keeps them apart: `distance is None` plus
    `source == "lexical"`. Do not "normalise" it to a float; code that sorts on
    distance must handle `None`.
76. **A failed rerank is a 502, never a fallback.** When `rerank=true` and the
    cross-encoder cannot load or score, the route returns
    `502 {"detail": "Reranking service is unavailable. Please retry later."}`. Falling
    back to recall order with a 200 was considered and rejected: the caller asked for
    a configuration, and returning an un-reranked list would report a configuration
    that never ran — a false positive the evaluation harness would record as config C
    or D. `rerank=false` paths are unaffected by a broken reranker; a test asserts
    that.
77. **The Postgres test fixtures delete only rows they own.** Both
    `tests/test_retrieval_postgres.py` and `tests/test_rag_postgres.py` used to
    `DELETE FROM chunks` on setup and teardown. `TEST_DATABASE_URL` is commonly
    pointed at the compose database, so running `-m postgres` silently wiped the
    ingested corpus — observed once during Session 10 and re-ingested. Cleanup is now
    scoped by `source_path` prefix (`s10::lexical::`). Any new destructive fixture
    must do the same.
78. **RAG is two packages and the import edge is one-way.** The corpus half
    (`app/embedding_pipeline/`) never imports the query half
    (`app/generation/rag/retrieval/`); the query half imports `ChunkStore` and
    `OpenAIEmbedder` from the corpus half. `app/generation/rag/retrieval/README.md`
    documents the boundary and `tests/test_retrieval_maintainability.py` enforces the
    direction. A cycle here means the split was abandoned by accident.
79. **`mutmut` does not run on native Windows** (`use the WSL`, upstream issue #397),
    but it **does** run inside the Linux `api` container, and that is how the
    Session-10 gate is measured (`scripts/mutation_s10.ps1`, `[tool.mutmut]` in
    `pyproject.toml`). Result: 557 mutants, 479 killed — 86% overall, 98.6% of the
    486 a selected test reaches, 7 triaged survivors, 71 unmapped. Three config
    facts are load-bearing: mutmut 3.x wants `source_paths`; `also_copy` must name
    `app`, `data`, `evals`, `scripts`, `examples` or the sandbox cannot import;
    and the test selection is an explicit file list because the docs-link tests
    cannot pass in a partial copy. The gate is judged on the **mapped** rate —
    unmapped mutants are reported, never counted, because counting them would hide
    the gap and gating on them would demand hermetic tests for pre-Session-10
    database code. One mutmut defect to know about: it does not apply
    default-argument mutations reliably, so mutants 3 and 4 of `pipeline.retrieve`
    are reported as survivors even though applying them by hand fails
    `tests/test_hybrid_retrieve.py::test_the_signature_defaults_are_the_documented_ones`.
80. **`scripts/eval_retrieval_s10.py` must use one event loop for the whole run.**
    Calling `asyncio.run` once per configuration reuses a cached async engine whose
    pooled connections belong to the previous loop, and fails with
    `'NoneType' object has no attribute 'send'` (gotcha 57's cause). `run_all()`
    wraps every configuration in a single `asyncio.run`.

81. **`grounded=false` means the model was never called — it is not a failure.**
    When no retrieved chunk is close enough (`RETRIEVAL_DISTANCE_THRESHOLD`, 0.65, an
    upper bound on cosine distance), `orchestrator` returns
    `estimator.unavailable_estimate()` before assembling or generating: no
    modules, no hours, `citations=[]`, `confidence_pct=0`, `validation_retries=0`.
    The response is a 200. Retrying the same transcript changes nothing; the fix is
    a corpus or query problem, not a retry. Gotcha 82 says where to look.
82. **The distance floor lives in the chain, not in `/v1/retrieval/search`.**
    `Settings.RETRIEVAL_DISTANCE_THRESHOLD` (default 0.65) is passed by
    `orchestrator._ground` only. The retrieval route filters on it solely when the
    request supplies `distance_threshold`, so the same query legitimately returns
    chunks there and `grounded=false` here. Do not "fix" the route to apply the
    setting: its callers ask for the nearest chunks, even poor ones. Calibration:
    relevant queries 0.43–0.60, an unrelated topic 0.71–0.72.
83. **The estimate idempotency store is in-process and dies on restart.**
    `app/generation/rag/idempotency.py` is a 256-entry FIFO `OrderedDict` behind a
    lock, keyed by `sha256(idempotency_key + "\x00" + transcript)`. A restart
    forgets every entry, and `uvicorn --workers N` gives each worker its own store,
    so a replay can miss by landing elsewhere. Redis is the production answer. A
    replay reports the **stored** `pipeline_ms`, not the cache's response time.
84. **Citations are validated against `sources_of(context)`, not against the
    retrieved set.** A chunk truncated out of the prompt for the 3,000-token budget
    was retrieved but cannot be cited; `validation.verify_citations` rejects it, and
    after one corrective retry the request is a 502
    `CitationValidationError`. If you add a chunk to the prompt without adding it
    to `sources_of`, every honest citation to it fails; if you add it to
    `sources_of` without putting it in the prompt, you have reopened the hole the
    check exists to close. `assemble`, `sources_of` and `included_chunks` share one
    inclusion decision — keep it that way.
85. **Two `grounded` flags mean two different things.**
    `GroundedEstimate.grounded` is the *context* fact: some retrieved chunk reached
    the prompt. `EstimatedTask.grounded` is the *line* fact: this line is backed by
    evidence. A live run legitimately returns `grounded=true` with lines whose
    status is `insufficient` — the estimate was produced from evidence, and some of
    its scope has none. Do not collapse the two; the UI, the report and the retry
    policy all read them separately.
86. **The schema, not the prompt, enforces per-line integrity.**
    `EstimatedTask`'s validator rejects `grounded=true` with no sources,
    `grounded=false` with sources, and `grounded=false` with hours. Instructor
    retries a schema violation, so `estimator.generate_estimate` caps the call at
    `max_retries=2` — six billed attempts on a model that keeps missing the rule is
    a cost bug, not resilience. A cheaper model failing this validator is a
    *prompt* problem: fix `system.j2`, not the validator.
87. **`ragas` is an optional extra, never a `dev` dependency.** It pulls
    `scikit-network`, which has no linux/py3.14 wheel and needs `g++`; the slim
    image has none, so `dev` membership makes `uv sync` inside the `api` container
    fail and takes `docker compose exec api pytest -q` with it. Score with
    `uv run --extra ragas python scripts/score_ragas_s11.py …`. The collector needs
    no part of that stack, and `ragas` also hard-imports
    `langchain_community.chat_models.vertexai`, absent from langchain-community
    0.4.x — the scorer installs a stub before importing it.
88. **Provider-specific request options belong on the Router deployment, not on the
    call.** LiteLLM's `Router` reuses ONE kwargs dict when it retries the fallback
    deployment. The DeepSeek-only
    `extra_body={"thinking": {"type": "disabled"}}` used to ride the call, so the
    fallback answered `BadRequestError: Unrecognized request argument supplied:
    thinking` — configured, and dead at the same time. `LLMWrapper._deployment_params`
    now builds `litellm_params` per deployment (model, provider-correct `api_key`,
    and the thinking switch when that deployment needs it); `_build_call_kwargs`
    only adds it on the direct `model_override` path, which bypasses the Router.
    Adding a provider-specific knob: put it on the deployment.
89. **Contradiction synthesis is deliberately NOT built (`session_11_live` parity gap
    we accepted).** `quality/synthesis.py` (`HourRange` from the dispersion of
    neighbour hours) and the `task_hours` consensus it feeds are absent here, and so
    is the 20k-line `data/task_corpus.json` (`historical_task` chunks) they search.
    The Session-12 agent does not need them: its tools are `search_budgets`,
    `calculate_estimate` and `validate_estimate`, none of which reads a range. **The
    reference's `session_12_live` DOES need them** — its phase-2 `/hours` imports
    `task_hours.estimate_all`, which imports `quality.synthesis.synthesize_range`.
    So when that branch is planned, port `task_corpus` + `task_hours` + synthesis
    **first**: it is the most time-consuming item in it, and every later phase
    depends on its chunk type and corpus. Do not half-port it — a `HourRange` type
    with no neighbour consensus is dead code that looks finished.
90. **`RetrievedChunk.estimated_hours` is a public field now.** Session 12 added it,
    populated from the chunk's JSONB `metadata["estimated_hours"]`, so
    `POST /v1/retrieval/search` chunk objects carry it. A row with no key, or a
    non-numeric value, is `None` — never `0.0`, which is a real figure. It feeds the
    semantic gate's numeric anchor and the agent's `search_budgets`.
91. **The agent bypasses `LLMWrapper` on purpose, and that has three costs.** The
    manual Responses loop (`app/generation/agentic/agent_loop.py`) is the one
    deliberate exception; a maintainability test pins that it imports no wrapper.
    Consequences: (a) no LiteLLM fallback, so a provider outage is a hard 502; (b) the
    run records nothing in the usage ledger, so `GET /api/v1/usage` never sees agent
    spend — the route prices `response.usage` through `MODEL_COSTS` into the response
    instead; (c) `gpt-5-mini` had to be added to `MODEL_COSTS` (`0.25`/`2.00` per
    1M), or every run would report `$0.00` (gotcha 6). `gpt-5` was added later
    (`1.25`/`10.00`) for the same reason — it is in `ALLOWED_AGENT_MODELS`, and a model
    the route accepts but the table omits under-reports real spend.
    `tests/test_llm_wrapper.py::test_every_agent_allow_list_model_is_priced` now pins
    the pairing, so adding a model to the allow-list without a rate fails the suite.
92. **The semantic gate grades entailment; `verify_citations` grades referential
    integrity.** The gate proves the number is *supported* by the cited chunk, via a
    deterministic median anchor plus ONE batched judge call per estimate (never per
    line — a performance test pins it). A degraded line drops `confidence_pct` to 40.
    An **unavailable judge never degrades a line**: `_judge` returns `None` on failure
    and the veto is skipped.
93. **Augmentation runs before assembly and preserves ids.** `quality/augmentation`
    compresses content and edge-loads the order. It must never change `chunk_id`,
    `document_id`, `distance` or `source`, or the citation machinery breaks. It runs
    before `assemble`/`sources_of` so the one inclusion decision still governs all
    three consumers.
94. **The runtime toggles degrade to `Settings`, never raise.** `app/runtime_config`
    reads a Redis hash and falls back to `Settings` on any read failure.
    `synthesis_enabled` is declared and **inert** — gotcha 89 says why.
95. **Every toggle key needs a `Settings` field of the same name, upper-cased.**
    `_settings_default` returns `None` for a key with no field, and `bool(None)` is
    `False` — so a toggle silently reads off while the code consuming the setting
    runs with its own default. `AUGMENTATION_ENABLED` / `AUGMENTATION_COMPRESS` /
    `AUGMENTATION_REORDER` / `SYNTHESIS_ENABLED` were added for exactly this reason
    after the live UI showed every checkbox unchecked. `test_runtime_config_wiring.py`
    pins the pairing structurally.
96. **`mutmut` 3.8.1 mis-classifies mutants in this repo, so its rate is a floor,
    not the truth.** Five survivors sampled by hand (2026-11-21) all failed the
    suite when applied manually: a `reasoning={"EFFORT":…}` key rename, an
    `enumerate(None)`, a `<=`→`<` bound inversion, a `not x`→`x` logic inversion,
    and a `getattr(line, None, …)`. The tool appears to treat a mutant that errors
    (pytest exit 2) as not-killed. **Verify a survivor by applying its diff before
    calling it a coverage gap**, and put `rm -rf mutants` before any re-run — results
    are cached per mutant hash. Also load-bearing: every file the mutants need must
    be in `pytest_add_cli_args_test_selection`, or its mutants read as survivors
    because no selected test imports the module.
97. **`POST /v1/estimate/stages/verify` takes `kept_chunks` as JSON objects.**
    `VerifyRequest.kept_chunks` is typed `list` to avoid importing the retrieval
    schema into the generation schemas; the route validates each entry into a
    `RetrievedChunk` before the gate. Without that coercion the gate raises
    `AttributeError` on `chunk.chunk_id` and the route answers 502.
98. **The agent refuses an estimate it cannot ground, and the refusal is a 200.**
    `run_estimation_agent` counts how many `search_budgets` calls returned at least
    one historical item. A run that ends with **zero** evidence stops with
    `stopped_reason="out_of_scope"`, returns `estimate=None` and **skips the final
    parse** — so an invented answer is never laundered into a structured table. This
    exists because a wooden-house transcript (`"Una casa de madera de 3 pisos…"`)
    produced 5,929 h of construction work with an empty trace: the model answered
    without calling a tool, and the loop treated "no tool calls" as success. The
    route keeps the RAG chain's convention (`grounded=false` is also a 200) and puts
    the explanation in `message`; the UI renders it with `st.error`. Two limits to
    state plainly: (a) the gate is **evidence-based, not a domain classifier** — an
    out-of-scope request phrased so that it matches a budget chunk can still earn an
    estimate, and the `system.j2` scope paragraph is the only defence there; (b) the
    message has two variants, "no search ran" (scope) and "searches found nothing"
    (corpus gap), because the second is fixed by ingesting budgets, not by rewriting
    the transcript.
