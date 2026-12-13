# Architecture

## Context

One FastAPI application turns a transcription or a typed brief into a software
project estimation. It is a course project: one process, no authentication, no
multi-tenancy. Persistence is Postgres for the vector store and the ingestion
job rows, and process memory for sessions and usage totals. Three Streamlit apps
are plain HTTP clients of the API.

Redis is optional at runtime. When it is unreachable the exact-match cache logs a
warning and the request proceeds uncached; when it lacks RediSearch the semantic
cache stays a no-op. The API does not depend on Redis to answer.

## Container view (docker compose)

```text
browser
   |
   v
streamlit  :8501   streamlit_app_loader.py (seven tabs)   <-- the ONLY published port
   |  HTTP, ESTIMATOR_API_BASE_URL=http://api:8000  + X-Service-Token
   v
api  (no host port)  uvicorn app.main:app
   |        |
   |        +--> LiteLLM Router / OpenAI SDK
   |             primary:   deepseek/deepseek-flash
   |             fallback:  gpt-4o-mini
   |             aux calls: gpt-4o-mini (critic, summarizer, metadata, anchors)
   |
   v
redis  :6379       redis/redis-stack:7.4.0-v0 (RediSearch; RedisInsight on :8001)

All four services live on one compose network. Only `streamlit` publishes a host port
(spec 031); the API is reached by service name from inside it, and `curl
http://localhost:8000/health` from the host fails on purpose.
```

Both services build from **one** image — `estimator:local`, declared once in the
`x-estimator-image` anchor — (`python:3.14-slim`, dependencies installed with
`uv sync --frozen --no-install-project` under a BuildKit cache mount for
`/root/.cache/uv`). The image is **self-contained**: it copies `app/`, all eight
`streamlit_*.py` modules, `scripts/`, `data/`, `alembic/` and `alembic.ini`, and runs
`docker-entrypoint.sh` (migrations, then `exec "$@"`). The strict compose adds no source
bind mount — only `exercises/`, because the tabs write run bundles there. The dev override
(`docker-compose.dev.yml`) re-adds the bind mounts, the reload flags and the API/database
ports. Changes to `pyproject.toml`, `uv.lock` or `Dockerfile` need a rebuild. Spec 028
covers why the image is shared and where the uv cache lives; spec 031 covers the boundary,
the entrypoint and the probes.

A Postgres container (`pgvector/pgvector:pg16`, host port 5433) backs both
persistence layers. It holds four application tables: `pseudonym_mappings` and
`ingestion_jobs` (ingestion, spec 011), plus `documents` and `chunks` with the
`vector` extension enabled (the RAG store, spec 012). Migration `0004_rag_fts`
adds a stored `chunks.content_tsv` column and a GIN index over it; the HNSW
index is untouched. Since Session 13 the `AsyncPostgresSaver` checkpointer adds
its own three tables in the same database — `checkpoints`, `checkpoint_writes`
and `checkpoint_blobs` — created by `setup()` at startup, not by a migration.

Outside compose the default `DATABASE_URL` is a SQLite file at `var/estimator.db`,
so the test suite and a plain `uvicorn` run need no database. `DATABASE_URL` is
the only switch between the two; the SQL is portable.

## Component map

| HTTP surface | Router | Service / collaborator | Schemas | Dependency factory |
| --- | --- | --- | --- | --- |
| `POST /api/v1/estimate` | `app/routers/estimations.py` | `app/services/llm_service.py` → OpenAI SDK direct to DeepSeek | `app/schemas/estimation_schema.py` | none (module-level `get_settings`) |
| `POST /api/v1/estimate/stream` | same router | `LLMWrapper.complete_stream` → LiteLLM Router, `EstimationCache` | same module | `get_llm_wrapper` |
| `POST /api/v1/new-estimate` | same router | `render_estimation_prompt` → `LLMWrapper.complete` → `UsageLedger` | `app/schemas/new_estimation_schema.py`, `app/schemas/usage_schema.py` | `get_llm_wrapper`, `get_usage_ledger` |
| `GET /api/v1/usage` | same router | `UsageLedger.totals` | `usage_schema.py` | `get_usage_ledger` |
| `POST /sessions`, `GET /sessions/{id}` | `app/routers/sessions.py` | `SessionStore` | router-local `CreateSessionResponse`, `SessionInfoResponse` | `get_session_store` |
| `POST /sessions/{id}/estimate` | same router | `EstimationService.estimate_conversational`, attachments, guardrails, compression, metadata | `new_estimation_schema.py` | `get_estimation_service`, `get_session_store` |
| `POST /sessions/{id}/estimate-acb` | same router | `EstimationService.estimate_with_acb` → `Boss` + `Critic` | `new_estimation_schema.py`, `acb.py`, `critic.py` | same |
| `GET /health` | `app/main.py` | `Settings` | plain dict | none |
| `POST /embeddings/ingest` | `app/embedding_pipeline/router.py` | `RagIngestService` → chunker + `OpenAIEmbedder` + `ChunkStore` (one transaction) | `app/embedding_pipeline/schemas.py` | `get_rag_ingest_service` |
| `POST /embeddings/compare` | same router | `ChunkingComparator` → eight `Chunker` strategies + `OpenAIEmbedder` (nothing persisted) | `app/embedding_pipeline/analysis/comparison.py` | `get_embedder`, `build_chunkers` |
| `POST /v1/retrieval/search` | `app/generation/rag/retrieval/router.py` | `pipeline.retrieve` → embedder + `ChunkStore.search`/`search_lexical` + `reciprocal_rank_fusion` + `CrossEncoderReranker` | `app/generation/rag/retrieval/schemas.py` | `get_embedder`, `get_chunk_store`, `get_retrieval_session_factory`, `get_reranker` |
| `POST /v1/estimate/from-transcript` | `app/generation/rag/estimate_router.py` | `orchestrator.estimate_from_transcript` → reformulator + `pipeline.retrieve` + context assembler + estimator + citation validation + idempotency store | `app/generation/rag/schemas.py` | router-local `get_estimate_settings`; otherwise module-level `get_settings`, lazy `get_llm_wrapper`, `get_idempotency_store` |
| `POST /v1/estimate/stages/{reformulate,retrieve,assemble,generate}` | same router | the same stage functions, called one at a time | `app/generation/rag/schemas.py` + router-local stage bodies | same |
| `POST /v1/estimate/stages/verify` | same router | `quality.hallucination.gate_estimate` (median anchor + one batched judge) | `HallucinationReport` (S12) | `get_llm_wrapper` |
| `POST /v1/estimate/stages/structure`, `POST /v1/estimate/tasks/hours` | same router | `render_structure_prompt` → `LLMWrapper.complete_structured`; `task_hours.estimate_all` → `retrieve()` over `historical_task` chunks | `GenerateResult` / `TaskHoursResult` (S13) | `get_llm_wrapper`; `task_hours` self-wires the retriever |
| `POST /v1/estimate/agent` | `app/generation/agentic/router.py` | `agent_loop.run_estimation_agent` → raw Responses API; `agent_tools` (`search_budgets` wraps `retrieve()`) | `app/generation/agentic/agent_schemas.py` | `get_async_openai_client` (S12) |
| `POST /v1/estimate/agent/structure`, `POST /v1/estimate/agent/hours` | same router | `app/domain/agent_estimation.py` conductor → `run_structure_agent` / `run_task_hours_recovery_agent` + `task_hours` + `make_retrieval_backend` | `GenerateResult` / `TaskHoursResult` (S13) | `get_async_openai_client` (S13) |
| `POST /v1/estimate/graph` | `app/routers/estimate_graph.py` | `app.state.graph` (a compiled LangGraph `StateGraph` built in `lifespan`) → five nodes over `app/domain/graph` | `app/domain/schemas/graph_estimation.py` (S13) | none — the graph and its checkpointer are app state |
| `POST /v1/estimate/graph/live` (+ `/{id}/resume`, `/{id}/state`, `/stream`, `/{id}/resume-stream`, `/{id}/progress`, `/{id}/proposal`) | `app/routers/estimate_graph_live.py` | `app.state.live_graph` (a second compiled `StateGraph`, `build_live.py`) → the agents in `app/domain/graph/agents/` with a `Send` fan-out and two `interrupt()` gates; `live_state` derives `GraphRunState`, `activity` feeds `/progress` | `app/domain/schemas/graph_estimation.py` (S13 live) | `get_graph_activity` (Redis or in-process); the graph shares the S13 checkpointer |
| `POST /v1/estimate/supervisor` (+ `/{id}/resume`, `/{id}/state`) | `app/routers/estimate_supervisor.py` | `app.state.supervisor_graph` (a third compiled `StateGraph`, `app/domain/graph/supervisor/build.py`) → a hand-built `Command` router with a step budget, a legality guard and a fallback ladder, four agents gated by `AGENT_PRIVILEGES`, and one confidence-triggered `interrupt()` gate; `app/domain/graph/supervisor/contract.py` derives `SupervisorRunState` | `app/domain/schemas/supervisor_estimation.py` (S14) | the graph shares the same checkpointer, with `s14:<id>` thread ids |
| `POST /embeddings/index/runs`, `GET /embeddings/index/jobs/{id}`, `GET /embeddings/index/stats` | `app/routers/corpus_index.py` | `CorpusIndexService` → `RagIngestService` per document; `ChunkStore.corpus_stats` | `corpus_index.py` models | `get_corpus_index_service`, `get_chunk_store` (S12) |
| `GET/PUT /api/v1/config/retrieval` | `app/routers/runtime_config_router.py` | `app/runtime_config.py` (Redis hash, `Settings` fallback) | router-local | — (S12) |
| `POST /api/v1/ingestion/runs`, `GET /api/v1/ingestion/jobs/{id}` | `app/routers/ingestion.py` | `app/ingestion/orchestrator.py` + repositories | `app/schemas/ingestion.py` | catalog, loader, registry, job session factory |

Forty-one paths appear in the OpenAPI document (forty-two operations: the
config route answers `GET` and `PUT`, the two newer graphs add their verbs, and
`/health/ready` is the Session-15 addition). `/docs` and
`/redoc` are FastAPI's own pages, served because `app/main.py` passes `docs_url` and
`redoc_url` explicitly.

### Layering

```text
app/routers/*, app/generation/rag/estimate_router.py,
app/generation/rag/retrieval/router.py, app/routers/estimate_graph.py,
app/routers/estimate_graph_live.py, app/routers/estimate_supervisor.py
                       HTTP only: parse, delegate, translate exceptions
        |
        v
app/domain/*           conductors that compose two generation siblings:
                       agent_estimation.py (the two-phase agent),
                       graph/ (the LangGraph StateGraph),
                       graph/agents/ + build_live.py (the live multi-agent flow)
                       and graph/supervisor/ (the model-routed supervisor)
app/services/*         pipeline logic, provider calls, caches, orchestration
app/generation/rag/*   the four retrieval configurations, the estimation chain,
                       task_hours (per-task consensus), agent_retrieval
        |     \
        |      +--> app/prompts/loader.py (Jinja2 templates on disk)
        |      +--> app/guardrails/*   (input layers, output filter)
        |      +--> app/sessions/*     (models, store, tiers, compression, metadata)
        |
        v
app/schemas/*          Pydantic contracts; validators are the first line of defence
```

`app/services/llm_service.py` is the exception: it bypasses the wrapper entirely and
talks to the DeepSeek API with the OpenAI SDK, with no cache, no fallback and no
ledger entry. `app/domain/` is the other structural addition: it exists so the
`rag` and `agentic` siblings compose in a conductor instead of importing each other.
Its shared `app/domain/schemas/agent_trace.py` is the reason `rag` response schemas
can carry the agent's trace without a cross-sibling import.

Dependency factories in `app/dependencies.py` are `lru_cache`d and lazy. They build
`EstimationCache`, `LLMWrapper`, `UsageLedger`, the OpenAI client, the semantic cache,
`EstimationService` and `SessionStore` on first use, which is what lets a test replace
any one of them through `app.dependency_overrides`.

## Request flows (compact)

Legacy transcription:

```text
POST /api/v1/estimate
  -> generate_estimation -> build_system_prompt (Python + context/examples.py)
  -> OpenAI SDK, max_tokens=8000 -> truncation guard -> cost_llm (4 dp)
  -> 200 EstimationResponse{estimation, model, provider, usage}
```

Streaming:

```text
POST /api/v1/estimate/stream
  -> wrapper.complete_stream
  -> cache lookup (estimation:v2:<sha256>)
       hit  -> one token frame + usage frame (all zeros)
       miss -> LiteLLM Router -> token frames -> usage frame -> cache.set
  -> done frame; any exception -> error frame (status already 200)
```

Typed:

```text
POST /api/v1/new-estimate
  -> render_estimation_prompt(version="v1")
  -> wrapper.complete (default max_tokens=4000)
  -> cache hit? -> 200 with cached tokens, cost 0.0
  -> cache miss -> Router -> normalise -> cache.set
  -> ledger.record -> 200 {text, prompt_version, cache_hit, usage}
```

Conversational:

```text
POST /sessions                    -> SessionStore.create -> 201 {session_id}
POST /sessions/{id}/estimate
  -> session lookup (404) -> attachment extraction (415/422) -> fence into transcript
  -> input guardrail (400) -> resolve tier -> render v3 prompt
  -> messages = [system] + [summary?] + anchors + window + current user
  -> Instructor structured call -> validators -> output filter
  -> append one turn -> compression -> metadata refresh -> TurnObservation
  -> 200 StructuredEstimationResponse (502 on provider failure)
GET  /sessions/{id}               -> metadata, window size, anchors, summary, last tier
```

Retrieval:

```text
POST /v1/retrieval/search
  -> resolve mode/rerank/rrf_k/recall_k (request field, else Settings)
  -> embed the query once
  -> vector branch: ChunkStore.search (optional distance_threshold)
  -> hybrid? lexical branch: ChunkStore.search_lexical (plainto_tsquery, ts_rank_cd)
  -> hybrid? fuse the two ranked id lists with reciprocal_rank_fusion(k=rrf_k)
  -> rerank? CrossEncoderReranker.rerank(top_n=RERANK_TOP_N)   failure -> 502
  -> 200 RetrievalResult{chunks, search_mode, rerank, candidates_evaluated,
                         search_time_ms, low_confidence}
```

Grounded estimate:

```text
POST /v1/estimate/from-transcript
  -> idempotency lookup (only with a key)          hit -> stored body, cached=true
  -> reformulate: transcript -> EstimationQuery   LLM failure -> fallback source
  -> retrieve search_query with RETRIEVAL_DISTANCE_THRESHOLD (0.65)
       no chunks -> 200 with grounded=false, citations=[], no generation call
  -> augment? compress each chunk + edge-load the order (ids unchanged)   [S12]
  -> assemble: <source id=…> blocks, 3000-token budget, whole-chunk
  -> generate: one grounded LLM turn              failure -> 502
  -> validate citations against sources_of(context)
       unknown ids -> one corrective retry -> still unknown -> 502
  -> semantic gate? median anchor + one batched judge      degraded -> confidence_pct=40  [S12]
  -> store under the idempotency key -> 200 EstimateFromTranscriptResponse
```

Agentic estimate (Session 12):

```text
POST /v1/estimate/agent
  -> model allow-list check (422) -> async OpenAI client (none -> 503)
  -> responses.create(transcript + 3 tool schemas, reasoning, store=true)
  -> repeat while the turn returned a function_call:
       dispatch each call (search_budgets -> retrieve(); calculate; validate)
       -> function_call_output per call_id -> chained by previous_response_id
     stop on a turn with no call, or at max_iterations
  -> no search_budgets hit at all?  -> out_of_scope (no estimate, no parse)
  -> otherwise responses.parse(text_format=AgentEstimate)  failure -> no_final_estimate
  -> price usage from MODEL_COSTS -> 200 {estimate, trace, iterations,
                                          stopped_reason, usage, message}
     any provider error -> 502   (no LLM-level fallback, by design)
```

Actor-Critic-Boss:

```text
POST /sessions/{id}/estimate-acb
  -> same prelude and guardrail -> resolve tier
  -> Boss.run(max_iterations=BOSS_MAX_ITERATIONS)
       actor(feedback)  -> prompt re-rendered with <critic_feedback>
       critic(draft)    -> CriticFeedback (accept | needs_iteration | reject)
       decision         -> accept | iterate | synthesize
  -> one assistant turn appended (only the final result)
  -> 200 ACBResponse (structured result + BossTrace)
```

Full step-by-step detail, including state and cost semantics, is in
[data-flows.md](data-flows.md).

## Where state lives, and what a restart destroys

| State | Stored in | API restart | uvicorn `--reload` (code save) | Second worker |
| --- | --- | --- | --- | --- |
| Usage ledger (`UsageLedger`) | process memory | lost | lost | forked, not shared |
| Sessions (`SessionStore`) | process memory (plain dict) | lost | lost | forked, not shared |
| Exact-match cache entries | Redis, `estimation:v2:<sha256>` | survives | survives | shared |
| Semantic cache index | Redis, index `estimations`, prefix `estimation:semantic` | survives | survives | shared |
| Settings | `lru_cache`d per process | rebuilt | rebuilt | per worker |
| Prompt templates | files under `app/prompts/` | survive | survive | shared |
| Vector store (`documents`, `chunks`) | Postgres volume | survives | survives | shared |
| Cross-encoder weights | `hf_cache` compose volume (`HF_HOME`) | survive | survive | shared |
| Ingestion jobs, pseudonym mappings | Postgres volume (or `var/estimator.db`) | survives | survives | shared |
| Estimate idempotency store (`IdempotencyStore`) | process memory, 256 entries FIFO | lost | lost | forked, not shared |
| Runtime quality toggles | Redis hash `estimator:runtime_config`, `Settings` fallback | survives | survives | shared |
| Graph checkpoints (`checkpoints`, `checkpoint_writes`, `checkpoint_blobs`) | Postgres volume, created by `AsyncPostgresSaver.setup()`; shared by the pre-work and live graphs (`s13l:` thread prefix) | survives | survives | shared |
| Live-graph activity feed (`graph:activity:<id>`) | Redis list with a TTL, in-process dict when Redis is unreachable | lost | lost | shared (Redis) / per worker (fallback) |
| Graph checkpoints on a laptop/SQLite run | process memory (`MemorySaver`) | lost | lost | per worker |
| Browser state (`st.session_state`) | Streamlit process | lost | lost on rerun | per session |

Two consequences worth remembering:

- Redis entries survive an API restart, but `docker compose down` removes the Redis
  container and, with it, the cache: the compose stack declares no volume for it.
- Sessions and totals are per worker. Running uvicorn with more than one worker
  breaks the conversational guarantee; the code assumes one. The estimate
  idempotency store has the same property: a replay may miss by landing on a
  different worker, and a restart means the estimate is generated again.

## Degradation matrix

| Failure | Behaviour |
| --- | --- |
| Redis unreachable | `EstimationCache.get`/`set` log `cache_get_failed`/`cache_set_failed`; requests proceed uncached |
| `OPENAI_API_KEY` absent | `get_openai_client` returns `None`; semantic cache disabled; moderation skipped; embeddings unavailable |
| Redis without RediSearch | `get_semantic_cache` returns `None` before building the vectorizer |
| Moderation call fails | Input moderation fails open and logs `moderation_call_failed`; regex layers still run |
| Critic call fails | `CriticFeedback(verdict="accept", confidence_in_review=0)` — the draft passes through |
| Summarizer call fails | The previous rolling summary is kept |
| Anchor LLM classifier fails | Falls back to the regex detector |
| Metadata LLM extractor fails | Merged heuristic metadata is kept |
| Auxiliary model provider fails | One retry on `AUX_FALLBACK_MODEL` for calls that pass `model_override` |
| Streaming error mid-response | `error` SSE frame; the HTTP status was already 200 |
| Embedder or vector store unwired | `/v1/retrieval/search` returns 500 `"Embedding service is not available."`; other flows unaffected |
| Cross-encoder cannot load or score | `rerank=true` returns 502 `"Reranking service is unavailable. Please retry later."`; `rerank=false` never loads it |
| Nothing clears the estimate's distance floor | `/v1/estimate/from-transcript` returns 200 with `grounded=false`, `citations=[]`, `confidence_pct=0`; the generation model is never called |
| Reformulation LLM unavailable | The query is the truncated transcript with `source="fallback"` and confidence ≤ 0.3; the request still runs |
| Estimate generation fails | 502 `"The estimation model is unavailable. Please retry later."`; the provider error stays in the log |
| Semantic gate's judge call fails | The line is **not** degraded: `_judge` returns `None` and the veto is skipped, so a broken provider cannot defame a good estimate (gotcha 92) |
| `OPENAI_API_KEY` absent, agent route | 503 — the agent needs the Responses API specifically; a DeepSeek-only deployment is valid configuration |
| OpenAI provider fails, agent route | 502 with a generic body; the loop has no LiteLLM fallback by design (gotcha 91) |
| Redis unreachable, runtime toggles | `GET /api/v1/config/retrieval` answers from `Settings`; a read failure logs and degrades (gotcha 94) |
| `DATABASE_URL` is SQLite, or Postgres unreachable, at startup | The graph is compiled with a `MemorySaver`; `POST /v1/estimate/graph` answers `checkpointer: "memory"` and the run is not resumable (gotcha 99) |
| One component's search fails inside the graph | That component is skipped into `errors`; the run continues and lands `status: "needs_review"` |
| The task corpus has no `historical_task` chunks | Every component is unbudgeted, the estimate has no references, `status: "needs_review"`; no crash |
| `OPENAI_API_KEY` absent, agent two-phase routes | 503, same as `/v1/estimate/agent` |

## Session-7 to Session-13 subsystems

Seven subsystems were added after Session 6 and are part of the running service:

- **Embedding + vector store** (specs [010](../specs/010-session-7-embedding-pipeline.md),
  [012](../specs/012-session-8-pgvector-and-search.md)) —
  `app/embedding_pipeline/`, exposed as `POST /embeddings/ingest`. Chunks budget
  components structurally, embeds them with `text-embedding-3-small`, and
  persists each budget as a `documents` row plus its embedded `chunks` in **one
  transaction**. Retrieval is k-NN by cosine distance in SQL through an HNSW
  index (spec [015](../specs/015-session-9-hnsw-index.md)). The Session-8
  `POST /search` route was retired in Session 10; query-time retrieval is the
  next bullet.
- **Query-time retrieval pipeline** (Session 10) —
  `app/generation/rag/retrieval/`, exposed as `POST /v1/retrieval/search`.
  `ChunkStore.search` supplies the vector branch and `ChunkStore.search_lexical`
  the full-text branch; hybrid mode fuses the two ranked lists with reciprocal
  rank fusion, and an optional cross-encoder reranker
  (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, lazily loaded) reorders the
  recalled candidates. `SemanticRetriever` and `app/embedding_pipeline/retriever.py`
  survive from Session 8 but no route uses them: the `/search` router was deleted
  and `/v1/retrieval/search` calls `ChunkStore` through the pipeline instead. The
  split is deliberate: the **corpus half** (`app/embedding_pipeline/`: chunking,
  embedding, ingest, the `chunks` table) and the **query half**
  (`app/generation/rag/retrieval/`) have different lifecycles. The import edge is
  one-way — retrieval imports from `app/embedding_pipeline`, never the reverse.
- **Grounded estimation chain** (Session 10 T0B, per-line citations in Session 11)
  — `app/generation/rag/` (the modules beside `retrieval/`), exposed as
  `POST /v1/estimate/from-transcript` and six `POST /v1/estimate/stages/*`
  routes (reformulate, retrieve, assemble, generate, verify, structure). Transcript
  → `EstimationQuery` → chunks → `<source>` context → `GroundedEstimate` (per-line
  `grounded` + `sources`) → `verify_citations` → `CitationReport`. It is the
  *grounded* consumer of query-time retrieval (four others followed in Sessions 12
  and 13). Prompts live in
  `app/prompts/rag_reformulation/v1/` and `app/prompts/rag_grounded_estimation/v1/`.
  See [data-flows.md](data-flows.md) §11, spec
  [017](../specs/017-session-10-grounded-estimation.md) and spec
  [018](../specs/018-session-11-verifiable-citations.md).
- **Data ingestion** (spec [011](../specs/011-session-7-data-ingestion.md)) —
  `app/ingestion/` + `app/persistence/`, exposed as
  `POST /api/v1/ingestion/runs` and `GET /api/v1/ingestion/jobs/{job_id}`.
  Catalog-validated, cleaned, validated and pseudonymized parsing with a job row
  per run. Persists job rows and pseudonym mappings; not the documents.
- **Generation-quality stages** (Session 12, spec [020](../specs/020-session-12-augmentation-and-gate.md))
  — `app/generation/rag/quality/`. `augmentation` compresses each source to its key
  points and edge-loads the order before assembly; `hallucination` grades every
  grounded line with a deterministic median anchor plus one batched judge call and
  exposes `POST /v1/estimate/stages/verify`. Both run inside
  `orchestrator._ground`, gated by the runtime toggles below. `estimated_hours`
  became a public field on `RetrievedChunk` so the anchor has something to compare
  against.
- **The hand-written agent** (Session 12, spec [022](../specs/022-session-12-agent.md))
  — `app/generation/agentic/`, exposed as `POST /v1/estimate/agent`. A manual
  reason→act→observe loop over the raw OpenAI Responses API: three flat `strict`
  tools (`search_budgets` wraps `retrieve()`, `calculate_estimate` is pure
  arithmetic, `validate_estimate` runs guardrails), chained with
  `previous_response_id`, terminating on a turn with no tool call or at a cap. An
  estimate is only parsed and returned when at least one `search_budgets` call
  returned a historical budget; otherwise the run reports `out_of_scope` with a
  `message` and no estimate (gotcha 98). It is
  the only route that bypasses `LLMWrapper`, deliberately (gotcha 91). It is a
  second consumer of retrieval and does **not** re-implement it.
- **Corpus expansion and runtime toggles** (Session 12, spec
  [021](../specs/021-session-12-corpus-expansion-and-toggles.md)) —
  `app/generation/rag/index_service.py` + `app/routers/corpus_index.py`
  (`/embeddings/index/{runs,jobs,stats}`), and `app/runtime_config.py` +
  `app/routers/runtime_config_router.py` (`GET/PUT /api/v1/config/retrieval`). The
  toggles read a Redis hash and fall back to `Settings` on any failure, so the API
  still answers without Redis.
- **Per-task hours consensus** (Session 13, spec
  [024](../specs/024-session-13-task-corpus-and-hours.md)) —
  `app/generation/rag/task_hours.py` + `data/task_corpus.json`, generated by
  `scripts/build_task_corpus.py`. The corpus is a seeded, task-granular set of
  records ingested under the `historical_task` chunk type in the **same** `chunks`
  table; `estimate_all` runs a distance-weighted consensus over each task's nearest
  neighbours and returns no hours when nothing is close enough. Contradicting
  neighbours become an `HourRange` (`app/generation/rag/quality/synthesis.py`)
  behind
  `SYNTHESIS_ENABLED`.
- **The two-phase agent** (Session 13, spec
  [025](../specs/025-session-13-agent-live-parity.md)) —
  `app/domain/agent_estimation.py` composes `app/generation/agentic/` with `rag`'s
  retrieval and consensus. `POST /v1/estimate/agent/structure` proposes the
  module→task tree with no hours; `POST /v1/estimate/agent/hours` runs the
  deterministic consensus first and hands **only** the tasks it could not ground to
  a recovery loop whose `derive_task_hours` tool reuses the same consensus function.
  The deterministic counterparts are `POST /v1/estimate/stages/structure` and
  `POST /v1/estimate/tasks/hours`.
- **The estimation graph** (Session 13, spec
  [026](../specs/026-session-13-langgraph-flow.md)) — `app/domain/graph/`, exposed as
  `POST /v1/estimate/graph`. Five sequential nodes (`extract_requirements` →
  `classify_components` → `search_budgets` → `generate_estimate` →
  `validate_and_consolidate`) over a `TypedDict` state with three `operator.add`
  reducers, a conditional exit on `status`, an `AsyncPostgresSaver` checkpointer
  (`MemorySaver` fallback, labelled in the response) and one Logfire span per node.
  The run artifacts (`trace.jsonl`, `graph.mmd`/`.dot`, `run_report.md`) are written
  by the CLI and the Streamlit tab into `exercises/session-13/`, never by the API.

### Two database stacks, one URL

`app/persistence/database.py` owns both:

| Stack | Driver | Used by | Session helpers |
| --- | --- | --- | --- |
| sync | `psycopg` | ingestion jobs and mappings (BackgroundTasks, admin operations) | `get_engine`, `get_session_factory`, `SessionLocal`, `get_session` |
| async | `asyncpg` | `/embeddings/ingest`, `/v1/retrieval/search` and the estimate chain's retrieval step (real request path) | `get_async_engine`, `get_async_session_factory` |

Both read `Settings.DATABASE_URL`; `_async_database_url()` swaps the driver token
for the async stack, so there is one configuration value. Both engines are built
**lazily** and cached per URL — importing the module opens nothing.

### Two declarative bases, on purpose

`app.persistence.models.Base` holds the portable ingestion tables (SQLite and
Postgres). `app.embedding_pipeline.store.models.RagBase` holds the Postgres-only
vector tables. A `Vector` column on the shared base would make
`Base.metadata.create_all()` fail on SQLite, which is how the ingestion tests
build their temporary database. `alembic/env.py` points `target_metadata` at both.

Both stacks are described in `data-flows.md` §6–8 and §10. Neither touches the
estimation, streaming, session or ACB paths: retrieval is its own endpoint and
`EstimationService` does not consult the corpus. The corpus is read by the
separate grounded-estimation chain described below, which calls retrieval rather
than being called from it.

### Composition: retrieval → estimation

The loop is closed. `app/generation/rag/orchestrator.py::estimate_from_transcript`
is the composition point: it calls the retrieval primitive in order to estimate,
and `POST /v1/estimate/from-transcript` mounts it. Its order is
idempotency lookup → reformulate → retrieve → assemble → generate → validate
citations (one corrective retry) → store → return.

- `query_reformulator.reformulate` turns the transcript into an
  `EstimationQuery`: a `summary` for the answer and an English `search_query`
  for the corpus, which is English while the transcripts are usually Spanish.
  Any LLM failure degrades to a truncated-transcript query with
  `source="fallback"` and confidence ≤ 0.3; only a blank transcript is fatal.
- `retrieval.pipeline.retrieve` runs the Session-10 pipeline and this caller
  passes `Settings.RETRIEVAL_DISTANCE_THRESHOLD` (0.65), so an unrelated brief
  returns no chunks instead of the five nearest. `/v1/retrieval/search` still
  applies no floor of its own.
- `context_assembler.assemble` renders the survivors as `<source>` blocks (each
  carrying `id` and `document_id`) under a 3,000-token budget, whole-chunk, rank
  order preserved; `sources_of` and `included_chunks` return what was actually
  emitted, and citations are checked against that set.
- `estimator.generate_estimate` makes one grounded LLM turn. An empty retrieval
  never reaches it: the chain answers `grounded=false` with no modules, no hours
  and no citations.
- `validation.verify_citations` refuses a citation to a chunk that was not in the
  context, with one corrective retry before `CitationValidationError`. Its
  `CitationReport` separates grounded, dangling and insufficient lines, so a line
  with no evidence is visibly marked as such rather than silently sized.

The primitive/composition split survives untouched. `/v1/retrieval/search` still
returns the evidence and stops, its four configurations and their measured
precision are unchanged, and the `POST /v1/estimate/stages/*` routes expose each
step of the chain one at a time for inspection (four at Session 10; `verify`
joined in Session 12 and `structure` in Session 13, so there are six today). What the chain deliberately
does not add: metadata filters, query expansion and multi-index routing (forbidden
by the Session-10 brief), auth, and a Redis-backed idempotency store
(`app/generation/rag/idempotency.py` is process-local and dies on restart).

[`arquitectura-actual.md`](../arquitectura-actual.md) remains the Session-9
diagnosis: a real trace of a meeting transcript through the then-current
`/search`, the five failures measured from it, and the modules that would close
the loop. The modules it proposes are the ones above; the document is history,
not a description of the current gap.
