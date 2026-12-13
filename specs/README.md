# Specs — spec-driven development

Every change that is bigger than a bug fix gets a spec here **before** the code.
The spec is the contract: it says what problem is being solved, what the API
looks like, and how the result was verified. Code that contradicts an accepted
spec is a bug in one of the two — decide which, then fix it.

> **Renumbering, 2026-09-27.** 001–003 originally held the typed-flow, usage and
> totals specs. Backfilling the surface that predates this folder moved those three to
> **004–006**, so that the numbers follow the order the system was actually built in.
> An older note saying "spec 001/002/003" about the typed flow, usage reporting or the
> totals means 004/005/006 today. No number was reused.
>
> **Renumbering, 2026-12-06.** The Session-13 live graph was drafted as **030** while
> **029** was held for the Session 14 supervisor. Session 14 has not been written, and
> the live graph has been built, so the two swap: **029** is the Session 13 live graph
> (Implemented), **030** is reserved for the Session 14 supervisor (planned). Same rule
> as above — numbers follow the build order — and 029 had never been used, so no number
> is reused. A note saying "spec 030" about the live graph means 029 today.

## Workflow

1. Copy `TEMPLATE.md` to `NNN-short-kebab-title.md`, the next free number.
2. Fill it in and set **Status: Draft**. Drafts are cheap; argue here, not in review.
3. Move it to **Accepted** when the approach is settled, then implement.
4. After implementing, fill in **Verification** with the real evidence (test names,
   commands you actually ran, observed output) and set **Status: Implemented**.
5. If a later spec overrides this one, set **Superseded by NNN** rather than deleting
   it — the reason a decision changed is worth as much as the decision.

Statuses: `Draft` · `Accepted` · `Implemented` · `Superseded by NNN`.

## Rules

- One spec per change, numbered in the order the work **landed** (creation order where
  it matches; see the two renumbering notes above). Numbers are never reused.
- Write the API contract as it will actually be called: fields, types, status codes.
- "Verification" means evidence, not intention — name the tests and paste the output
  that proves it. If something was not verified, say so in its own line. A spec that
  claims more than was checked is worse than no spec.
- Record the **non-goals**. Half of the value of a spec is what it refuses to do.
- Ground truth lives in the code. If a spec and the code disagree, check both before
  trusting either.

## Index

- [001 — Transcription estimation endpoint](001-transcription-estimation-endpoint.md)
  — Implemented · `POST /api/v1/estimate`, the prompt with reference examples, and the
  truncation guard that stops an empty estimation coming back as a 200
- [002 — Streaming estimation endpoint](002-streaming-estimation-endpoint.md)
  — Implemented · SSE frames, the wire-ready event vocabulary, and why the blocking
  generator runs in a threadpool
- [003 — Exact-match Redis cache (CAG)](003-exact-match-redis-cache.md)
  — Implemented · key derivation from the rendered prompt, the versioned prefix, and
  degrading to uncached when Redis is unreachable
- [004 — Prompt v1 estimation endpoint](004-prompt-v1-estimation-endpoint.md)
  — Implemented · typed request, versioned Jinja prompts, and the `response_model` bug
  that turned every success into a 500
- [005 — Usage and cost reporting, including cache hits](005-usage-cost-and-cache-hit-reporting.md)
  — Implemented · why a replay reports the cached tokens at zero cost, and why the two
  flows report a replay differently on purpose
- [006 — Running usage totals](006-running-usage-totals.md)
  — Implemented · the process-local ledger and `GET /api/v1/usage`, with the
  restart/reload limit recorded as a known one
- [007 — Conversational sessions, attachments and the structured response split](007-conversational-sessions.md)
  — Implemented · the `/sessions` endpoints, why `EstimationResponse` earned a
  sibling instead of a required `result` field, and the semantic-cache degradation
  that lets vanilla Redis keep serving requests
- [008 — Session 6: hybrid memory, audience tiers, Actor-Critic-Boss, evals](008-session-6-memory-tiers-and-acb.md)
  — Implemented · anchor/ summary compression, the tier resolver and prompt v3, the
  Critic+Boss loop and its audit trail, per-turn telemetry, and the `evals/` and
  `evals/stress/` harnesses
- [009 — Session 6: per-turn observation, memory drift metrics, stress runner](009-session-6-stress-and-report.md)
  — Implemented · the 13-field `turn_observed` event, `MemoryDriftMetric`, the
  `N âˆˆ {1,3,6,10,20}` scenario builder, and the filled stress report
- [010 — Session 7: embedding pipeline](010-session-7-embedding-pipeline.md)
  — Implemented · structural chunking with a contextual header, batched
  `text-embedding-3-small` calls, `POST /embeddings/ingest`, and the three-pair
  cosine sanity check
- [011 — Session 7: data ingestion](011-session-7-data-ingestion.md)
  — Implemented · the versioned catalog, JSON/TXT parsers, cleaning + Pandera
  validation and pseudonymization **inside** the run, job tracking, and the
  architecture-decision CLI
- [012 — Session 8: pgvector persistence and semantic search](012-session-8-pgvector-and-search.md)
  — Implemented · `documents`/`chunks` on a separate `RagBase`, a dialect-guarded
  migration, one-transaction ingest with a unique `source_path`, and k-NN
  search by cosine distance in SQL — with no vector index, on purpose
- [013 — Session 8 extras: runtime model configuration and the chunking lab](013-session-8-runtime-config-and-chunking-lab.md)
  — Implemented (chunking lab) · eight chunkers behind one interface, the comparison endpoint and CLI, and a real `COMPARISON_REPORT.md`. The runtime model-configuration half is deferred.
- [014 — Session 9: architectural diagnostic and the search query bound](014-session-9-prework-trace.md)
  — Implemented · `arquitectura-actual.md`, the three probe transcripts and `examples/trace_s09.py`, plus one code change: `MAX_QUERY_CHARS` 2,000 → 20,000. No retrieval behaviour was added.
- [015 — Session 9: HNSW index and query-time ef_search](015-session-9-hnsw-index.md)
  — Implemented · `ix_chunks_embedding_hnsw` on `chunks.embedding` and `SET LOCAL hnsw.ef_search = 40` inside the search transaction
- [016 — Session 10: hybrid search and cross-encoder reranking](016-session-10-hybrid-and-rerank.md)
  — Implemented · vector + full-text branches fused with RRF, an optional cross-encoder, `POST /v1/retrieval/search`, and migration `0004_rag_fts`
- [017 — Session 10: grounded estimation from a transcript](017-session-10-grounded-estimation.md)
  — Implemented · the reformulate → retrieve → assemble → generate → validate chain behind `POST /v1/estimate/from-transcript`, with one corrective citation retry
- [018 — Session 11: verifiable line-level citations](018-session-11-verifiable-citations.md)
  — Implemented · per-line `SourceReference`, the `grounded` integrity rule enforced by the schema, `verify_citations` → `CitationReport`, `document_id` in the context block, and a live run showing 2 `insufficient` lines with no hours
- [019 — Session 11: RAGAS generation-quality baseline](019-session-11-ragas-baseline.md)
  — Implemented · the five-query golden generation set with corpus-derived ground truth, the collector and the RAGAS scorer behind the four metrics, with the measured table and the reason `context_precision` = 1.000 means nothing on 60 chunks
- [020 — Session 12: context augmentation and the semantic hallucination gate](020-session-12-augmentation-and-gate.md)
  — Implemented · `RetrievedChunk.estimated_hours`, compress + edge-load augmentation before assembly, and a numeric anchor plus a single strict judge call grading every grounded line `grounded`/`degraded`/`insufficient`, with `/stages/verify` for the free arithmetic half. Its deferred `task_corpus` + `task_hours` + synthesis note was fulfilled by spec 024
- [021 — Session 12: corpus expansion and runtime retrieval toggles](021-session-12-corpus-expansion-and-toggles.md)
  — Implemented · `/embeddings/index/runs`, `/jobs/{id}` and `/stats` on the existing tables and `RagIngestService`, plus a Redis-backed `/api/v1/config/retrieval` that degrades to `Settings` when Redis is unreachable
- [022 — Session 12: the hand-written estimation agent](022-session-12-agent.md)
  — Implemented · the manual Responses-API loop, three flat `strict` tools wrapping `retrieve()`, the `STEP N` trace, `POST /v1/estimate/agent`, the CLI and the sample kit
- [023 — Session 12: the Streamlit agent tab](023-session-12-agent-ui.md)
  — Implemented · a fourth tab that renders the estimate, the trace and the token/cost line, plus the RAG tab's runtime toggle panel
- [024 — Session 13: task corpus, `task_hours` and synthesis](024-session-13-task-corpus-and-hours.md)
  — Implemented · a seeded `historical_task` corpus, a filterable chunk type, per-task neighbour consensus, and `HourRange` behind `SYNTHESIS_ENABLED` (fulfils the deferred item in spec 020)
- [025 — Session 13: `session_12_live` parity](025-session-13-agent-live-parity.md)
  — Implemented · the deterministic wizard (`/stages/structure`, `/tasks/hours`), `make_retrieval_backend`, `derive_task_hours`, the two-phase agent and the conductor
- [026 — Session 13: the estimation flow as a LangGraph graph](026-session-13-langgraph-flow.md)
  — Implemented · typed state with three reducers, five nodes, a conditional exit, a Postgres checkpointer, Logfire, `POST /v1/estimate/graph` and the CLI
- [027 — Session 13: the graph tab and the exported run bundle](027-session-13-graph-ui-and-artifacts.md)
  — Implemented · a fifth Streamlit tab that triggers and renders runs, plus the `exercises/session-13/` artifact bundle
- [028 — Build-time and image-size reduction](028-build-time-and-image-size.md)
  — Implemented · one shared `estimator:local` image so Compose builds the Dockerfile once instead of twice, a BuildKit cache mount for uv so the 6.4 GB wheel cache stops being a layer and survives rebuilds, and a `.dockerignore` that excludes everything the Dockerfile does not `COPY`. Measured: two 20.6 GB images → one; the 13.6 GB dependency layer loses the 6.4 GB cache. No code or API change
- [029 — Session 13 live: two human gates, a `Send` fan-out and an agent package](029-session-13-live-graph.md)
  — Implemented · a keyed `merge_task_hours` reducer, a per-task `Send` fan-out, two `interrupt()` gates, the agent package, and a second compiled graph (`build_live_graph`) that leaves `POST /v1/estimate/graph` untouched
- [030 — Session 14 supervisor: model-owned routing, least privilege, human-in-the-loop](030-session-14-supervisor.md)
  — Implemented · a hand-built `StateGraph` + `Command` router with three deterministic brakes, `AGENT_PRIVILEGES` + `guarded_dispatch`, a confidence-triggered `interrupt()` gate with typed approve/adjust/reject, and a third compiled graph at `/v1/estimate/supervisor`
- [031 — Session 15: the container boundary, the service token, and the S14-live variants](031-session-15-deployment.md)
  — Implemented · a strict root compose (only the UI publishes), a dev override, self-contained images + an entrypoint, a blank-disabled `X-Service-Token` middleware, a readiness probe, CI + a route contract, and the S14-live competition/sandbox variants off by default

## How these were written

**001–003 are backfilled**: they describe code that already existed, written at the end
of the session that built 004–006 rather than before it. They read as a record, and
their "Verification" sections say plainly where evidence is missing — spec 003 has no
test coverage at all, which is now written down instead of being assumed.

**004–006 were also written after their code**, for the same reason: the folder was
created at the end of that session.

**007 was written after the Session-5 code**, documenting the fix that made it run
(schema split, router mount, missing settings and prompts). Everything from **008 on
is written first**, which is the point of the folder.

**012 is Implemented** with its evidence recorded. **013 is partly implemented**:
the chunking lab landed and produced `COMPARISON_REPORT.md`; the runtime
model-configuration half was deferred, and the spec says so in its own words.
