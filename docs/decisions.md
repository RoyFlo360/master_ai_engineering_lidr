# Decisions

An index of the numbered specs in `specs/`. Each spec is the contract for a change:
problem, decision, API, verification. Open the file for the reasoning; this page is
for finding *that* a decision exists.

| # | Spec | Status | One line |
| --- | --- | --- | --- |
| 001 | [Transcription estimation endpoint](../specs/001-transcription-estimation-endpoint.md) | Implemented | `POST /api/v1/estimate` from a raw transcription, with a prompt built from reference examples and a truncation guard so an empty answer cannot return 200. |
| 002 | [Streaming estimation endpoint](../specs/002-streaming-estimation-endpoint.md) | Implemented | SSE streaming with a fixed frame vocabulary (`token`, `usage`, `done`, `error`) and the blocking generator driven from a threadpool. |
| 003 | [Exact-match Redis cache (CAG)](../specs/003-exact-match-redis-cache.md) | Implemented | Cache keys derived from the rendered prompt plus generation knobs, a versioned prefix, and degradation to uncached when Redis is unreachable. |
| 004 | [Prompt v1 estimation endpoint](../specs/004-prompt-v1-estimation-endpoint.md) | Implemented | The typed `/new-estimate` flow and versioned Jinja prompts, including the `response_model` mistake that turned every success into a 500. |
| 005 | [Usage and cost reporting, including cache hits](../specs/005-usage-cost-and-cache-hit-reporting.md) | Implemented | Why a replay reports cached tokens at zero cost on `/new-estimate`, and why streaming reports zeros instead. |
| 006 | [Running usage totals](../specs/006-running-usage-totals.md) | Implemented | The process-local `UsageLedger` and `GET /api/v1/usage`, with the restart/reload limitation recorded as known. |
| 007 | [Conversational sessions, attachments and the structured response split](../specs/007-conversational-sessions.md) | Implemented | The `/sessions` endpoints, local pdf/docx extraction, the separate `StructuredEstimationResponse`, and semantic-cache degradation. |
| 008 | [Session 6: hybrid memory, audience tiers, Actor-Critic-Boss, evals](../specs/008-session-6-memory-tiers-and-acb.md) | Implemented | Anchors plus rolling summary, the tier resolver and prompt v3, the Critic+Boss loop with its audit trail, per-turn telemetry, and the eval harnesses. |
| 009 | [Session 6: per-turn observation, memory drift metrics, stress runner](../specs/009-session-6-stress-and-report.md) | Implemented | One structured per-turn telemetry event, drift metrics, the stress CLI and its report. |
| 010 | [Session 7: embedding pipeline](../specs/010-session-7-embedding-pipeline.md) | Implemented | Structural chunking of budget JSON, batched OpenAI embeddings, a typed ingest response, and a standard-library cosine script. Persisted nothing — superseded by 012. |
| 011 | [Session 7: data ingestion](../specs/011-session-7-data-ingestion.md) | Implemented | Catalog-driven ingestion with clean/validate, pseudonymization, job records and two HTTP endpoints. |
| 012 | [Session 8: pgvector persistence and semantic search](../specs/012-session-8-pgvector-and-search.md) | Implemented | `documents`/`chunks` on their own declarative base, a dialect-guarded migration, one-transaction ingest with a unique `source_path`, and k-NN search by cosine distance. No vector index, by design — the index is spec 015. |
| 013 | [Session 8 extras: chunking lab (and runtime model configuration, deferred)](../specs/013-session-8-runtime-config-and-chunking-lab.md) | Implemented (chunking lab) | Eight chunkers behind one `Chunker` ABC, compared by `POST /embeddings/compare` and `scripts/compare_chunkers.py`, with the results in `COMPARISON_REPORT.md`. Runtime model overrides (`GET/PUT /api/v1/config/models`) were deferred. |
| 014 | [Session 9: architectural diagnostic and the search query bound](../specs/014-session-9-prework-trace.md) | Implemented | `arquitectura-actual.md`, the three probe transcripts and a trace client. One code change: `MAX_QUERY_CHARS` 2,000 → 20,000 so a whole meeting transcript can be searched (the bound survives on `/v1/retrieval/search`). No retrieval behaviour changed. |
| 015 | [Session 9: HNSW index and query-time ef_search](../specs/015-session-9-hnsw-index.md) | Implemented | `ix_chunks_embedding_hnsw` on `chunks.embedding` (`vector_cosine_ops`, m = 16, ef_construction = 128) and `SET LOCAL hnsw.ef_search = 40` in `ChunkStore.search`. Replaces spec 012's sequential-scan baseline; no retrieval semantics change. |
| 016 | [Session 10: hybrid search and cross-encoder reranking](../specs/016-session-10-hybrid-and-rerank.md) | Implemented | Vector and full-text branches fused with RRF, an optional cross-encoder rerank, `POST /v1/retrieval/search`, and migration `0004_rag_fts`. Measured on 60 chunks: hybrid showed no lift and reranking cost ~36× latency for no precision@5 gain, so both stay off by default. |
| 017 | [Session 10: grounded estimation from a transcript](../specs/017-session-10-grounded-estimation.md) | Implemented | The T0B chain — reformulate, retrieve behind a 0.65 distance floor, assemble `<source>` context, generate, validate citations with one corrective retry — behind `POST /v1/estimate/from-transcript` and four stage routes, with an in-process idempotency store. An unrelated brief returns `grounded=false` instead of a guess. |
| 018 | [Session 11: verifiable line-level citations](../specs/018-session-11-verifiable-citations.md) | Implemented | Per-line `SourceReference{chunk_id, document_id, evidence}`, a `grounded` flag with schema-enforced integrity, `verify_citations` → `CitationReport` (grounded / dangling / insufficient), `document_id` in the context block, and the report in the response. |
| 019 | [Session 11: RAGAS generation-quality baseline](../specs/019-session-11-ragas-baseline.md) | Implemented | A five-query golden generation set with corpus-derived `ground_truth`, a collector over the real chain, and a RAGAS scorer producing `faithfulness`, `answer_relevancy`, `context_precision` and `context_recall` with an average row. |
| 020 | [Session 12: context augmentation and the semantic hallucination gate](../specs/020-session-12-augmentation-and-gate.md) | Implemented | `RetrievedChunk.estimated_hours`, compress + edge-load augmentation before assembly, and a numeric anchor plus a single strict judge call grading every grounded line `grounded`/`degraded`/`insufficient`, with `/stages/verify` for the free arithmetic half. Carries the deferred `task_corpus` + `task_hours` + synthesis note. |
| 021 | [Session 12: corpus expansion and runtime retrieval toggles](../specs/021-session-12-corpus-expansion-and-toggles.md) | Implemented | `/embeddings/index/runs`, `/jobs/{id}` and `/stats` on the existing tables and `RagIngestService`, plus a Redis-backed `/api/v1/config/retrieval` that degrades to `Settings` when Redis is unreachable. |
| 022 | [Session 12: the hand-written estimation agent](../specs/022-session-12-agent.md) | Implemented | A manual reason→act→observe loop over the Responses API, three flat `strict` tools (`search_budgets` wrapping `retrieve()`, `calculate_estimate`, `validate_estimate`), the `STEP N` trace, `POST /v1/estimate/agent`, the CLI and the sample kit. The one deliberate exception to "everything goes through `LLMWrapper`". |
| 023 | [Session 12: the Streamlit agent tab](../specs/023-session-12-agent-ui.md) | Implemented | A fourth tab rendering the estimate, the trace and the token/cost line, plus the RAG tab's runtime toggle panel. A client: it recomputes nothing. |
| 024 | [Session 13: task corpus, `task_hours` and synthesis](../specs/024-session-13-task-corpus-and-hours.md) | Implemented | A seeded `historical_task` corpus, a filterable chunk type in the one `chunks` table, per-task distance-weighted consensus, and `HourRange` behind `SYNTHESIS_ENABLED` — fulfils spec 020's deferred item. |
| 025 | [Session 13: `session_12_live` parity](../specs/025-session-13-agent-live-parity.md) | Implemented | The deterministic wizard (`/stages/structure`, `/tasks/hours`), `make_retrieval_backend` wrapping `retrieve()`, `derive_task_hours`, the two-phase agent and the conductor. |
| 026 | [Session 13: the estimation flow as a LangGraph graph](../specs/026-session-13-langgraph-flow.md) | Implemented | Typed state with three reducers, five pure nodes, a conditional exit, a Postgres checkpointer with a labelled `MemorySaver` fallback, Logfire, `POST /v1/estimate/graph` and the CLI. Hours, not engineer-days. |
| 027 | [Session 13: the graph tab and the exported run bundle](../specs/027-session-13-graph-ui-and-artifacts.md) | Implemented | A fifth Streamlit tab that triggers and renders runs, plus the deterministic `exercises/session-13/` artifact bundle (`logs.txt`, `trace.jsonl`, `graph.mmd`/`.dot`, `run_report.md`). A client: it recomputes nothing. |
| 028 | [Build-time and image-size reduction](../specs/028-build-time-and-image-size.md) | Implemented | One shared `estimator:local` image so Compose stops building the Dockerfile twice, a BuildKit `--mount=type=cache` for uv so the 6.4 GB wheel cache stops being a layer and survives rebuilds, and a `.dockerignore` that excludes everything the Dockerfile does not `COPY`. Operators only: no HTTP or package changes. |
| 029 | [Session 13 live: two human gates, a `Send` fan-out and an agent package](../specs/029-session-13-live-graph.md) | Implemented | A keyed `merge_task_hours` reducer, a per-task `Send` fan-out, two `interrupt()` gates, the agent package, and a second compiled graph (`build_live_graph`) mounted under `/v1/estimate/graph/live`. The pre-work `POST /v1/estimate/graph` and its fifth tab stay untouched. |
| 030 | [Session 14 supervisor: model-owned routing, least privilege, human-in-the-loop](../specs/030-session-14-supervisor.md) | Implemented | A hand-built `StateGraph` + `Command` router with a step budget, a legality guard and a deterministic fallback ladder; a declarative `AGENT_PRIVILEGES` table enforced by `guarded_dispatch`; a confidence-triggered `interrupt()` gate with typed approve/adjust/reject; and a third compiled graph at `/v1/estimate/supervisor` sharing the checkpointer with the other two. |
| 031 | [Session 15: the container boundary, the service token, and the S14-live variants](../specs/031-session-15-deployment.md) | Implemented | A strict root compose where only the UI publishes a port, a dev override, self-contained images with migrations in an entrypoint, a blank-disabled `X-Service-Token` middleware with a call-time header seam in every client, a readiness probe, CI with a route-contract check, and the S14-live competition + sandbox variants absorbed (off by default). |

`specs/TEMPLATE.md` is the starting point for a new spec; `specs/README.md` explains
the workflow and status vocabulary.

## Notes on the index

- The numbering was reordered once: specs that were briefly 001–003 became 004–006 so
  the numbers follow the order the system was built in. No number was reused, and a
  reference to "001" in an older note about the typed flow means spec 004 today.
- One artefact of that reorder survives: the H1 inside
  `specs/004-prompt-v1-estimation-endpoint.md` still reads "001 — Prompt v1 estimation
  endpoint". The file name and this index are authoritative; its Status and Scope
  lines are correct.
- Specs 001–003 and 004–006 were written after their code, as a record. From 008 on,
  the spec precedes the implementation.
- 010 and 011 were written before their code and are now Implemented; their
  Verification sections carry the real test and command output.
- 012 is **Implemented** (pgvector persistence and semantic search) with real
  evidence recorded. 013 is **partly Implemented**: the eight-strategy chunking
  lab ships with its report; the runtime model-configuration half was deferred by
  decision, and the spec records why.
- 014 is **Implemented**: the Session-9 diagnosis, its artifacts and the one
  enabling change (the `/search` query bound). It deliberately implements none of
  the evolution the deliverable proposes.
- 016 is **Implemented**: the retrieval half of the Session-10 brief. It records
  composition (a reformulator and a grounded estimate) as not shipped; that landed
  afterwards as spec 017, so the "no composition" limitation 016 left in
  `docs/architecture.md` is retired. Spec 016 retires `POST /search`; the route
  is no longer mounted.
- 017 is **Implemented**: the generation half of the Session-10 brief, including
  the distance floor that turns an unrelated brief into `grounded=false`. Its
  non-goals follow the brief (no metadata filters, no query expansion, no
  multi-index routing), and it adds none of them.
- 018 and 019 are **Implemented** (Session 11). 018 is the per-line citation
  contract — schema, verifier, prompt, response field and the Streamlit tab; its
  evidence is a live run (6 lines, 4 grounded, 0 dangling, 2 insufficient). 019 is
  the RAGAS baseline — the golden generation set, the collector and the scorer,
  with the measured table in `session11_report.md`. 019 also records why
  `context_precision` = 1.000 is an artefact of a 60-chunk corpus, not a result.
