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
app/main.py                    FastAPI app, CORS, /health, lifespan (also builds the graph + its checkpointer); mounts the estimations, sessions, embeddings, retrieval, estimate, ingestion, agent, corpus-index, runtime-config and estimate-graph routers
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
app/generation/rag/            the ESTIMATION chain (Session 10 T0B + Session 11), mounted at /v1/estimate: schemas (EstimationQuery, Citation, SourceReference, EstimatedTask with grounded/sources, GroundedEstimate, request/response + the S13 wizard contracts), errors (each class carries its HTTP status), observability (per-stage timer), query_reformulator (transcript -> EstimationQuery, non-fatal fallback), context_assembler (pure: <source> blocks with document_id + included_chunks), estimator (the one grounded generation turn), validation (verify_citations -> CitationReport: grounded/dangling/insufficient), idempotency (in-process, 256 entries, FIFO), orchestrator (estimate_from_transcript = the chain order), estimate_router (/v1/estimate/from-transcript + six /stages/* + /tasks/hours), prompt_builder (S13 structure user message), agent_retrieval (S13 make_retrieval_backend over historical_task chunks)
app/generation/rag/quality/    Session 12 quality stages: augmentation (compress + edge-load, id-preserving, runs before assembly) and hallucination (median numeric anchor + ONE batched judge call per estimate -> HallucinationReport); Session 13 synthesis (HourRange from neighbour dispersion)
app/generation/rag/task_hours.py  Session 13 per-task hours: compose_task_search_text + distance_weighted_consensus + estimate_one/estimate_all over the historical_task corpus
data/task_corpus.json          Session 13 seeded historical-task corpus (14 budgets -> 155 tasks), generated by scripts/build_task_corpus.py
app/domain/                    Session 13 composition layer: schemas/agent_trace.py (shared trace) + schemas/graph_estimation.py (the graph HTTP contract) + agent_estimation.py (the two-phase conductor) + graph/ (the LangGraph StateGraph)
app/routers/estimate_graph.py  Session 13: POST /v1/estimate/graph
app/routers/estimate_graph_live.py  Session 13 live: POST /v1/estimate/graph/live (+ resume / state / stream / resume-stream / progress / proposal); additive, the pre-work route is untouched
app/domain/graph/live_state.py  Session 13 live: pure build_run_state / progress_state (snapshot -> GraphRunState; the awaiting_human_review status is derived here)
app/domain/graph/activity.py   Session 13 live: describe_node (pure) + GraphActivityLog (Redis-backed, in-process fallback) for the per-agent feed
app/domain/graph/personas.py   Session 13 live: NODE_PERSONAS + persona_for, toggled by GRAPH_PERSONAS_ENABLED
app/domain/graph/build_live.py  Session 13 live: build_live_graph (the star: gates + Send fan-out), fan_out_hours, route_after_gate2
app/domain/graph/agents/       Session 13 live agent package: _common (pure module->task helpers), classifier, structure, hours (fan-out branch + recovery join), analysis, proposal, gates (two interrupt() gates)
app/domain/graph/supervisor/   Session 14: state.py (SupervisorState inherited from the live state + two keyed accumulators), privilege.py (AGENT_PRIVILEGES + guarded_dispatch + the agent_action audit), agents.py (the four specialists), supervisor.py (the hand-built Command router with a step budget, a legality guard and a fallback ladder), gate.py (review_reasons + human_review_gate), build.py (build_supervisor_graph, the star), contract.py (snapshot -> SupervisorRunState)
app/routers/estimate_supervisor.py  Session 14: POST /v1/estimate/supervisor + /{id}/resume + /{id}/state; additive, thread ids are s14:<id>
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
scripts/run_agent_s12.py       Session 12: run the hand-written agent over a transcript and print/write the trace
scripts/build_task_corpus.py   Session 13: generate data/task_corpus.json (seeded) and --ingest it as historical_task chunks
scripts/run_graph_s13.py       Session 13: run the LangGraph graph; --memory/--stub/--out/--no-export, --live/--decision/--proposal for the live flow, writes the exercises/session-13 run bundle
scripts/mutation_s13.ps1       Session 13: narrow [tool.mutmut] to the task-hours + graph targets and run the gate in the container
evals/golden_generation_s11.json  five queries with transcripts and corpus-derived ground_truth (Session 11)
streamlit_rag_tab.py           the grounded-RAG tab body: pure row builders + render_rag_tab, mounted by the loader
streamlit_agent_tab.py         the agentic-estimate tab body: pure row builders, describe_api_error (422/503/502 -> sentences), render_agent_tab; renders the refusal message for stopped_reason=out_of_scope
streamlit_supervisor_tab.py    Session 14 tab body: pure helpers (supervisor_url, build_start_payload, build_resume_payload, summarise_run, routing_rows, contribution_rows, pending_card) + export_run_bundle + render_supervisor_tab; starts /v1/estimate/supervisor, renders the routing history and the audit trail, resumes with approve / adjust / reject
scripts/run_supervisor_s14.py  Session 14: run the supervisor flow end to end; --transcript/--estimation-id/--memory/--decision/--overrides/--out, and --scripted for the free automated e2e that mocks the human
streamlit_graph_tab.py         Session 13 graph tab body: pure helpers (build_graph_payload, summarise_run, node_rows, component_rows, mermaid_of) + render_graph_tab; runs /v1/estimate/graph and writes the run bundle
streamlit_live_graph_tab.py    Session 13 live tab body: pure helpers (build_live_payload, build_resume_payload, summarise_run, pending_review, structure_rows, module_groups, report_headline, final_report, weak_point_rows, estimate_markdown) + export_run_bundle (trace.jsonl / run_state.json / estimate.md / checkpoint.txt / logs.txt under exercises/session-13/runs) + render_live_graph_tab; starts /v1/estimate/graph/live, recovers a run by id, renders the structure / the estimation report, resumes, saves the bundle
exercises/session-13/           Session 13 kit: README + sample_transcript_complex.txt + demo_ciclo_completo.txt (the live demo) + demo_ciclo_completo_run.txt (its recorded pause+resume trace); example_run_complex.txt lands there after the billed pre-work run; runs/ (gitignored)
exercises/session-14/           Session 14 kit: README + sample_transcript_edge_case.txt (trips the gate) + sample_transcript_happy_path.txt (the contrast) + example_run_edge_case.txt (the committed real run) + automated-mocked-test-20261207.txt (the committed scripted e2e); runs/ (gitignored)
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
app/prompts/graph/v1/          Session 13: extract.j2 / classify.j2 / estimate.j2 (the graph's three structured nodes)
app/prompts/graph_agents/v1/   Session 13 live: classifier.j2 / analysis.j2 / proposal.j2 (the agent package's own system prompts)
app/prompts/rag_structure/v1/  Session 13: system.j2 + user.j2 (brief -> module/task structure, deterministic wizard)
app/prompts/agentic_structure/v1/  Session 13: system.j2 + final_instruction.j2 (the structure agent)
app/prompts/agentic_hours_recovery/v1/  Session 13: system.j2 + final_instruction.j2 (the hours-recovery agent)
streamlit_app.py               streaming client (SSE) for /estimate/stream
streamlit_app_estimation_api.py  JSON client for /estimate
streamlit_app_loader.py        seven-tab client: typed /new-estimate + conversational /sessions + grounded RAG /v1/estimate/from-transcript (body in streamlit_rag_tab.py) + agentic estimate /v1/estimate/agent (body in streamlit_agent_tab.py) + estimation graph /v1/estimate/graph (body in streamlit_graph_tab.py) + live graph /v1/estimate/graph/live (body in streamlit_live_graph_tab.py) + supervisor /v1/estimate/supervisor (body in streamlit_supervisor_tab.py) — the one compose runs
evals/                         golden-set harness: dataset.py, metrics.py, run.py (CLI), golden_dataset.json (16 cases)
evals/stress/                  Session-6 stress harness: scenarios.py, metrics.py, run.py, analyze.py, fixtures/build_pdfs.py, REPORT.md
tests/                         hermetic pytest suite (1722 passing today + 25 opt-in Postgres tests, no network, no .env); conftest.py + factories.py hold the fakes, plus a session-scoped fixture that pins AI_SERVICE_TOKEN to an empty string
specs/                         spec-driven decisions, numbered 001–031; README.md explains the convention. 020–023 are the Session 12 specs, 024–027 the Session 13 pre-work, 028 the build-time/image-size change, 029 the Session 13 live graph, 030 the Session 14 supervisor, 031 the Session 15 container boundary (all Implemented)
MISSING-session{6..14}.md     gap analyses vs. the reference `ai-engineering/estimator` project, one per session (in docs/instrucctions-missing/)
Dockerfile                     python:3.14-slim; uv sync --frozen --no-install-project under a BuildKit `--mount=type=cache` for /root/.cache/uv; one image serves both api and streamlit; SELF-CONTAINED (copies app/, all eight streamlit_*.py, scripts/, data/, alembic/); ENTRYPOINT runs docker-entrypoint.sh, no HEALTHCHECK (probes live in compose)
docker-entrypoint.sh           spec 031: `alembic upgrade head` then `exec "$@"`; honours RUN_MIGRATIONS=false
docker-compose.yml             the STRICT file: redis + api + postgres + streamlit; ONLY streamlit publishes a host port; per-service healthchecks; api waits on service_healthy; streamlit gets env_file + exercises/ mount
docker-compose.dev.yml         spec 031 dev override: restores the API/database ports, the source bind mount and hot reload
.github/workflows/ci.yml       spec 031: changes -> lint-test (ruff + pytest, pgvector service) -> contract
app/middleware/service_token.py  spec 031: the X-Service-Token middleware (blank disables, probes/docs exempt)
app/http_auth.py               spec 031: service_auth_headers() — the client-side header seam, read at call time
app/health.py                  spec 031: GET /health (liveness, no dependencies) + GET /health/ready (503 + per-dependency checks)
docs/contract/streamlit-consumed-routes.json  spec 031: the 18 routes the clients call, checked in CI
scripts/check_contract.py      spec 031: imports the app, reads app.openapi(), asserts every consumed route exists
scripts/smoke_test.py          spec 031: post-deploy checks, stdlib only; the billed end-to-end is --with-estimate (off by default)
.dockerignore                  excludes host state plus every tree the Dockerfile does not COPY (tests/, docs/, specs/, rules/, evals/, exercises/, examples/) — the bind mount provides them at run time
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
| Estimation graph (S13) | `POST /v1/estimate/graph` | `graph/v1/{extract,classify,estimate}.j2` via `render_graph_system_prompt()` | `LLMWrapper.complete_structured` inside the LangGraph nodes; `search_budgets` reuses `make_retrieval_backend` over `historical_task` chunks; five sequential nodes, Postgres checkpointer (MemorySaver fallback) |
| Live graph (S13 live) | `POST /v1/estimate/graph/live` (+ resume / state / stream / resume-stream / progress / proposal) | `graph/v1/*.j2` for the agents that reuse them + `graph_agents/v1/{classifier,analysis,proposal}.j2` via `render_graph_agent_system_prompt()`; structure reuses `agentic_structure/v1/` | `LLMWrapper.complete_structured` in the classifier/analysis/proposal agents, the **raw Responses API** for the structure + hours-recovery agents (as S12); `Send` fan-out over per-task hours, two `interrupt()` gates, pooled Postgres checkpointer |
| Supervisor (S14) | `POST /v1/estimate/supervisor` (+ `/{id}/resume`, `/{id}/state`) | `graph/v1/{extract,classify,estimate}.j2` for the agents that reuse them; the router's own system prompt lives in `supervisor.py` | `LLMWrapper.complete_structured` for the router (`SUPERVISOR_ROUTER_MODEL`), the extractor and the consolidation; tools via `guarded_dispatch` → `agent_tools.dispatch_tool`; **model-owned routing** with a step budget, a legality guard and a fallback ladder; one confidence-triggered `interrupt()` gate |

The typed and conversational flows use prompt **versioning**; the version is a
string at the call site (`PROMPT_VERSION = "v1"` in `app/routers/estimations.py`,
`conversational_prompt_version = "v3"` in `EstimationService`), so switching
templates is a string change, not a refactor (add `v3/` beside `v2/`).

`docker-compose.yml` runs `streamlit_app_loader.py`, a seven-tab client: **Typed
estimation** (`/new-estimate`), **Conversational session** (`/sessions`),
**Grounded RAG (line citations)** (`/v1/estimate/from-transcript`, rendered by
`streamlit_rag_tab.py`), **Agentic estimate (manual loop)**
(`/v1/estimate/agent`, rendered by `streamlit_agent_tab.py`; it renders the `STEP N`
trace and the token/cost line), **Estimation graph (LangGraph)**
(`/v1/estimate/graph`, rendered by `streamlit_graph_tab.py`; it runs the graph,
renders the node trace and Mermaid topology, and writes the run bundle to
`exercises/session-13/`), **Live graph (human-in-the-loop)**
(`/v1/estimate/graph/live`, rendered by `streamlit_live_graph_tab.py`; it starts the
multi-agent run, can REOPEN a run by `estimation_id` (a Streamlit restart drops
`st.session_state`), renders the proposed structure at gate 1 and the estimation
report at gate 2 and on completion, resumes with approve / adjust / reject, and saves
the run bundle) and **Supervisor (multi-agent)** (`/v1/estimate/supervisor`, rendered
by `streamlit_supervisor_tab.py`; it runs the supervisor flow, renders the routing
history and the audit trail, and answers the confidence-triggered review card).
The RAG tab also carries the Session-12 runtime toggle panel
(`GET/PUT /api/v1/config/retrieval`). The other clients are run by hand.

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
- `POST /v1/estimate/agent/structure` and `POST /v1/estimate/agent/hours` — Session 13. The two-phase agent: structure proposes the module→task tree (no hours), hours runs the deterministic per-task consensus first and re-searches only flagged tasks. **422** on a bad field / unknown model, **503** without an OpenAI key, **502** on a provider failure (generic body). No auth.
- `POST /v1/estimate/stages/structure` and `POST /v1/estimate/tasks/hours` — Session 13 deterministic wizard behind the agent phases: structure → `GenerateResult`, hours → `TaskHoursResult` (hours, not days).
- `POST /v1/estimate/graph` — Session 13. `{transcript 100–50,000, estimation_id? (≤128)}` → `{estimation_id, checkpointer, status, estimate, requirements, components, budget_matches, errors, node_events, graph_mermaid, duration_ms}`. Runs the LangGraph `StateGraph`; **422** on a bad field, **503** when the graph could not be built (`app.state.graph is None`), **502** on a node/LLM failure (generic body). `checkpointer` is `"postgres"` or `"memory"` (the latter when SQLite/unreachable Postgres forced the fallback, gotcha 99). No auth.
- `POST /v1/estimate/graph/live` — Session 13 live. `{transcript 100–50,000, estimation_id? (≤128)}` → `GraphRunState {estimation_id, state: "running"|"paused"|"completed", pending_gate, complexity, structure, approved_modules, task_hours, estimate, analysis_report, proposal, status, errors}`. Runs the multi-agent graph to the first human gate; `status` reads `awaiting_human_review` while paused (derived, never stored). **422** on a bad field, **503** when the live graph could not be built (`app.state.live_graph is None`), **502** on a node/LLM failure. Thread ids are `s13l:<id>` so they never collide with `/graph`'s. No auth
- `POST /v1/estimate/graph/live/{id}/resume` — Session 13 live. `{decision: dict}` (gate-appropriate) → `GraphRunState`; **409** when nothing is pending (already completed or unknown), **502** on a resume failure
- `GET /v1/estimate/graph/live/{id}/state` — Session 13 live. The current snapshot; **404** for an unknown `estimation_id`
- `POST /v1/estimate/graph/live/stream` and `/{id}/resume-stream` — Session 13 live. **202** `GraphProgress` (`state="running"`); the run continues in a `BackgroundTask`
- `GET /v1/estimate/graph/live/{id}/progress` — Session 13 live. `GraphRunState` + the per-agent `activity` feed; never 404s (a not-yet-committed run reports `running`)
- `POST /v1/estimate/graph/live/{id}/proposal` — Session 13 live. Drafts the commercial proposal over the persisted estimate (no graph re-run); **409** when there is no estimate, **502** on an LLM failure
- `POST /v1/estimate/supervisor` — Session 14. `{transcript 100–50,000, estimation_id? (≤128)}` → `SupervisorRunState {estimation_id, state, status, pending_review, estimate, confidence, requirements, components, budget_matches, validation, human_decision, routing_history, agent_contributions, privilege_violations, errors}`. Runs the supervisor graph until the estimate is done or the review gate trips; `status` reads `awaiting_human_review` while paused (derived, never stored). **422** on a bad field, **503** when `app.state.supervisor_graph is None`, **502** on a node/LLM failure. Thread ids are `s14:<id>`. No auth
- `POST /v1/estimate/supervisor/{id}/resume` — Session 14. `{decision: "approve"|"adjust"|"reject", estimate_overrides?, note?}` → `SupervisorRunState`; **409** when nothing is pending, **422** on an unknown decision, **502** on a resume failure
- `GET /v1/estimate/supervisor/{id}/state` — Session 14. The current snapshot; **404** for an unknown `estimation_id`
- `POST /embeddings/index/runs` — Session 12. `{documents[1–200], document_type, chunk_type}` → **202** `{job_id, documents_total, status}`; **500** without the ingest service, **422** over 200 documents
- `GET /embeddings/index/jobs/{job_id}` — run status + documents processed; **404** if unknown
- `GET /embeddings/index/stats` — `{collections[{collection, documents, chunks, hnsw_indexed}], total_chunks}` (one `budget` collection); **500** when the store is unwired
- `GET /api/v1/config/retrieval` / `PUT` — Session 12 runtime toggles (Redis-backed, `Settings` fallback); **422** on an unknown key or an out-of-range number
- `POST /api/v1/ingestion/runs` — `{source_name}` → **202** `{job_id, source_name, status}`; unknown source → 404, `review`/`exclude` source → 400
- `GET /api/v1/ingestion/jobs/{job_id}` — job status, document count, error, timestamps; 404 if unknown
- `GET /health` — liveness; touches no dependency. `GET /health/ready` — Session 15; **200** `{status: "ready", checks}` or **503** `{status: "not_ready", checks}` naming the failing dependency (database / Redis). Both are exempt from `X-Service-Token`
- `GET /docs`, `GET /redoc`

## Run and verify

```shell
uv sync                                   # .venv from uv.lock
uv run pytest -q                          # the whole suite
uv run pytest -q tests/test_docs_links.py # the doc index and its links
uv run ruff check .                       # the CI lint gate (narrow ruleset, see pyproject)
uv run python scripts/check_contract.py   # every route the clients call exists in OpenAPI
uv run uvicorn app.main:app --reload      # API on :8000 (host run; no token unless .env sets one)
uv run streamlit run streamlit_app_loader.py

# Evals / stress (real LLM calls — run against a live API, not in the pytest suite)
uv run python -m evals.run --mode actor   # golden set, in-process; --mode acb for the Boss loop
uv run python -m evals.stress.fixtures.build_pdfs   # build the 5/20/50/100 KB PDFs once
uv run python -m evals.stress.run --http http://localhost:8000   # writes evals/stress/results.csv
uv run python evals/stress/analyze.py             # regenerate the REPORT.md tables from the CSV

docker compose up -d                      # strict: redis + postgres + api + streamlit; ONLY 8501 published
docker compose exec api pytest -q         # same suite, container's Python
docker compose logs -f api                # structlog output
docker compose restart api
docker compose -f docker-compose.yml -f docker-compose.dev.yml up   # dev: API on 8000, bind mounts, reload
uv run python scripts/smoke_test.py --base-url http://localhost:8501 --ai-url http://api:8000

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
89. **Contradiction synthesis and `task_hours` are BUILT (Session 13, spec 024).**
    Where this gotcha used to say "deliberately NOT built", the substrate now
    exists, in the order it prescribed: `scripts/build_task_corpus.py` +
    `data/task_corpus.json` (a seeded `historical_task` corpus),
    `app/generation/rag/task_hours.py` (`compose_task_search_text`,
    `distance_weighted_consensus`, `estimate_one`, `estimate_all`), and
    `app/generation/rag/quality/synthesis.py` (`HourRange` from the dispersion of
    neighbour hours). `SYNTHESIS_ENABLED` is no longer inert: `task_hours`
    consumes it. The corpus is generated, not copied — ours is 155 tasks at seed
    1300. Two facts stay true and load-bearing: the `historical_task` chunks live
    in the **same** `chunks` table (`HISTORICAL_TASK` beside
    `BUDGET_COMPONENT`; the `search` predicate filters on the column), and the
    per-task consensus reads `estimated_hours` from chunk metadata, so a corpus
    re-ingested without that key silently yields `has_match=False`, not a bug.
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
    reads a Redis hash and falls back to `Settings` on any read failure. All five
    keys now have a consumer: `synthesis_enabled` gates `task_hours`'s contradiction
    range (spec 024), the four augmentation keys gate the quality passes.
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
99. **The graph checkpointer falls back to `MemorySaver` on SQLite, and the response
    says so.** `lifespan` builds the graph with an `AsyncPostgresSaver` over
    `DATABASE_URL` (its `postgresql+psycopg://`/`+asyncpg` token stripped to a plain
    libpq DSN, `checkpointer.saver_conninfo`). When `DATABASE_URL` is not Postgres
    (the laptop/test default is SQLite, gotcha 43) or the server is unreachable, the
    app compiles the graph with a `MemorySaver` and sets
    `app.state.graph_checkpointer = "memory"`; `POST /v1/estimate/graph` echoes that
    in `checkpointer`. The run is coherent but **not resumable** — that is the honest
    label, not a silent downgrade. The checkpointer creates its own tables
    (`checkpoints`, `checkpoint_writes`, `checkpoint_blobs`) on first `setup()`; no
    Alembic migration is added. Two more facts the graph depends on: `nodes.py` reads
    `TASK_HOURS_*` and `GRAPH_*` settings, and its `search_budgets` calls
    `make_retrieval_backend` (which restricts to `historical_task` chunks, spec 024) —
    so a graph grounded on a corpus with no task hours lands `needs_review`, not a
    crash.
100. **`list(some_str)` is a list of CHARACTERS, and the graph tab shipped that bug.**
    `st.text_area(value=list(transcript))` rendered
    `['\ufeff', 'R', 'e', 'u', ...]` in the box, and the request would have carried
    that repr instead of the transcript. Fixed in `streamlit_graph_tab.initial_transcript`,
    which returns one `str`; `tests/test_streamlit_graph_tab.py` now drives the real
    render with a fake `streamlit` module and asserts `isinstance(value, str)`, plus a
    structural check that `value=list(` is absent from the module. Related: the kit
    transcripts are **copies of the Session-12 files, which carry a UTF-8 BOM** — a
    `\ufeff` at offset 0 becomes the transcript's first character. Read transcript files
    with `encoding="utf-8-sig"` (the two CLIs and the tab now do; `exercises/session-13/`'s
    copy was also rewritten BOM-free). The same `list()`-on-a-string mistake silently
    degrades anything that feeds a text widget or a prompt, so prefer a named helper
    over an inline expression you cannot test.
101. **A connection error in the graph tab used to render a raw repr — and its 503 is not
    the agent's 503.** `[Errno 111] Connection refused` is what a user saw while the
    `api` container restarted; that is the same failure class Session 12 fixed in the
    agent tab (`describe_api_error`), so `streamlit_graph_tab.describe_graph_error` now
    names the cause and the next step for an unreachable host, 422, 503, 502, 500 and
    any unexpected status. Two facts it encodes deliberately: the graph route's **503
    means the graph could not be built at startup** (`graph_init_failed`, see gotcha
    99), *not* a missing `OPENAI_API_KEY` as on `/v1/estimate/agent`; and the generic
    502/500 bodies are **not** quoted back at the user, only pointed at
    `docker compose logs api`. If you add a route error branch, teach this function —
    the tab is the only place the user sees the API's answer.
102. **`build: .` in two services builds the image twice, and an unmounted uv cache is
     stored twice.** `api` and `streamlit` each had `build: .` with no shared tag, so
    Compose ran `uv sync` once per service and produced two identical 20.6 GB images;
    and uv's download cache (~6.4 GB) was inside the dependency layer *and* beside the
    installed venv in `/opt/venv`, making that layer 13.6 GB for a 6.4 GB environment.
    Both fixed in spec 028: one `estimator:local` tag (the `x-estimator-image` anchor)
    with `build:` declared on `api` **only**, plus
    `RUN --mount=type=cache,target=/root/.cache/uv` so the wheels survive rebuilds
    without entering the image. Measured: image 20.6 GB → 10.4 GB, dependency layer
    13.6 GB → 6.79 GB, `uv sync` downloads 10m41s → 0 (31.7 s total), app-code-only
    rebuild **7.9 s**. Corollaries: the `# syntax=docker/dockerfile:1.7` first line is
    required for `RUN --mount` to parse (without BuildKit the directive is ignored and
    the old slow path runs); the `COPY pyproject.toml uv.lock` + `RUN uv sync` pair must
    stay above every `COPY` of app code or an app-only edit pays the full install;
    anything added to `.dockerignore` must not also be `COPY`ed by the Dockerfile; and
    declaring `build:` on *both* services that share one tag makes BuildKit export the
    same layers twice, concurrently, to the same name — that path stalls (observed),
    which is why the anchor holds only `image:`.
    **Do not mistake the export stall for the cache mount.** Exporting the 6.79 GB
    CUDA-heavy layer takes ~354 s plus ~98 s unpack on a Windows/OneDrive NTFS volume,
    so a build parked at `exporting layers` with ~9% of one core busy is slow, not
    deadlocked — let it finish. `sharing=locked` does not help and was removed. The
    remaining ~5 GB is CUDA (`nvidia/*` 3.0 GB + `triton` 996 MB) pulled in by
    `sentence-transformers` → `torch`; a CPU-only torch index is spec 028's follow-up,
    not a landed change.

103. **The live graph ships BESIDE the pre-work graph, and the two contracts are not
     interchangeable.** `POST /v1/estimate/graph` returns the pre-work shape
     (`checkpointer`, `node_events`, `graph_mermaid`); the live flow at
     `/v1/estimate/graph/live` returns `GraphRunState` (`state`, `pending_gate`,
     `task_hours`). `build.py` (pre-work) and `build_live.py` (live) compile two
     different graphs over one `EstimationState`; a change to one must not leak into the
     other — `tests/test_graph_live_flow.py` asserts the pre-work topology does not gain
     live nodes. Never "unify" the routes, and keep the thread-id prefixes apart
     (`s13l:` live, bare id pre-work): both graphs share one checkpointer, and a shared
     thread id would let LangGraph resume one flow's state into the other's topology.
104. **`interrupt()` RE-EXECUTES the node on resume, so a gate must call it FIRST.** Any
     write above `interrupt()` in a gate body runs twice on the second pass. That is why
     `agents/gates.py` interrupts before touching state, and why the accumulators are
     KEYED (`merge_task_hours` on `(module, task)`) rather than `operator.add`: a
     `Send` fan-out re-entered on resume would otherwise append a second row per task.
     `tests/test_graph_live_e2e.py` drives the real graph through both gates over a
     `MemorySaver` and asserts `len(task_hours) == tasks` after two resumes. If a new
     gate or a new accumulator appears, it gets the same treatment, not a plain concat.
105. **`awaiting_human_review` is derived by the router, never stored.** While paused the
     run is genuinely mid-node, so `live_state.build_run_state` computes the status from
     the snapshot's `next` + `interrupts`; writing it into state before the interrupt
     would break 104. A paused snapshot with `next` set but `interrupts` still empty is
     "running", not "paused" — that gap is real right after START, and `/progress` must
     report `running` rather than 404 until a node commits or a gate fires.
106. **`interrupt()` and `Command(resume=…)` are imported from `langgraph.types`, and the
     checkpoint payload must be JSON-serialisable.** Our per-task rows start life as
     `TaskHoursEstimate` Pydantic models; `task_hours` stores `model_dump()` dicts, not
     the models, or the checkpointer cannot persist the state. Cost of getting this
     wrong: a resume fails at `aget_state`, long after the run looked fine. Verifying
     costs nothing — the e2e test already round-trips the state through `MemorySaver`.

107. **The two human gates read DIFFERENT keys, and gate 1 fails toward "approve".**
     `human_gate_structure` reads `decision["approved"]` and, when it is absent, falls
     back to the proposed structure (`modules_from_structure`), so a resume payload
     that carries only `{"validated": false}` — the gate-2 shape — is a **silent
     approve** at gate 1. `human_gate_analysis` reads `decision["validated"]`. The
     Streamlit tab had exactly this defect (it sent `validated` to both gates); it was
     fixed by making `build_resume_payload` take the gate, and
     `tests/test_streamlit_live_graph_tab.py` pins both shapes. A new gate or a new
     client must send the shape ITS gate reads, and the gate must not paper over a
     missing key with a permissive default.

108. **A Streamlit tab's `st.session_state` is NOT durable storage — a restart wipes it.**
     The live tab held the current run only in `st.session_state["live_run"]`, so any
     `docker compose restart streamlit` (or a fresh browser session) left a blank tab
     while the run sat safely in the Postgres checkpoint. The tab now offers an
     explicit **Open run** recovery by `estimation_id` (it accepts a pasted id or a
     pasted route URL, `parse_run_id`) that reads `GET …/state`. When a UI "does
     nothing", check the API access log first: if the POST never arrived, the client
     never sent it and no amount of backend digging will help.
109. **A live resume takes minutes, so a short HTTP timeout aborts a HEALTHY run.**
     Gate 1 → gate 2 runs the per-task fan-out plus the analysis agent (measured
     ~2–3 min on 27 tasks). The tab's request timeout was 180 s, which would have
     reported a failure for a run that was still progressing. `LIVE_TIMEOUT_S = 900`
     now, wrapped in `st.spinner`. The graph keeps running whether or not the client
     waits — status is in the checkpoint, not in the connection.

110. **A view keyed on `pending_gate` disappears exactly when the run finishes.**
     The live tab rendered the estimate table only inside `if pending_gate.gate ==
     "final_review"`. A completed run has no pending gate, so the deliverable — the
     estimate — vanished at the one moment it matters and the reviewer saw only a
     "completed" line. Anything that is the RESULT of the flow must be rendered from
     the presence of the result (`estimate` non-empty), never from the presence of a
     pause. `final_report()` is the single reader, used both for the gate-2 review and
     for the completed run.

111. **A checkpoint is not a deliverable, and the live graph's trace was invisible over
     HTTP.** The live flow persisted every run in Postgres — so resuming worked — but
     `GraphRunState` did not carry the graph's own `events` accumulator, and the sixth
     tab wrote nothing to disk. A user who ran the flow three times had no trace to look
     at, and no amount of digging in `exercises/` would have found one. Two fixes:
     `GraphRunState.events` now exposes the node trace, and **Save run bundle** writes
     `trace.jsonl`, `run_state.json`, `estimate.md`, `checkpoint.txt` and `logs.txt` to
     `exercises/session-13/runs/`. The CLI's `--live` path uses the same writer, so a
     CLI run and a UI run leave identical files. Servers stay side-effect free; a client
     writes the bundle (`rules/development.md`).

112. **Two retrieval-backend protocols exist, and passing the wrong one fails SOFTLY.**
     `agent_retrieval.make_retrieval_backend` returns `(query, sectors) -> items`; the
     Session-13 live fan-out calls it that way. But `agent_tools.RetrievalBackend` is
     `(args) -> items` — `search_budgets` validates the model's raw arguments into a
     `SearchBudgetsArgs` and hands THAT to the backend. The supervisor reaches retrieval
     through `dispatch_tool`, so it needs the second shape: handing it the two-arg factory
     raised `TypeError` INSIDE `guarded_dispatch`, which the dispatcher recorded as a soft
     `error` row — every component searched, found nothing, and the estimate looked
     ungrounded for no visible reason. `make_args_backend` is the adapter;
     `tests/test_agent_retrieval_backend.py` pins it. A soft-failing tool is worse than a
     loud one precisely because the run still completes.

113. **An exporter is not a deliverable until something CALLS it.** The supervisor tab
     shipped `export_run_bundle` and a unit test that passed — because the test called the
     function directly. The render never triggered it, so a finished run lived only in
     memory and `exercises/session-14/` stayed empty while the test suite was green. The
     same trap as gotcha 111, one level up: the function existed, the button did not.
     Now a COMPLETED run saves itself on render (guarded by `st.session_state
     ["supervisor_saved_for"]` against `estimation_id`, so a redraw does not spray one
     directory per rerun) and **Save run bundle** covers a paused run or a manual re-save.
     The lesson generalises: test the RENDER, not just the helper — a helper test proves
     the code works, a render test proves the user can reach it.

114. **One image serves both services, so a Dockerfile `HEALTHCHECK` probes the WRONG port.**
     `api` and `streamlit` run the same `estimator:local` image with different commands
     (spec 028). A `HEALTHCHECK` in the Dockerfile would therefore run inside the Streamlit
     container, hit `http://localhost:8000/health`, find nothing (Streamlit listens on 8501)
     and mark the UI `unhealthy` — while the UI is perfectly fine. Health probes belong in
     `docker-compose.yml`, per service: `api` probes `/health`, `streamlit` probes its own
     `/_stcore/health`. `tests/test_docker_setup.py` asserts the Dockerfile has none.

115. **Deleting `AI_SERVICE_TOKEN` from the environment does NOT disable the guard.**
     `Settings` also reads the root `.env` FILE (`app/config.py`: `env_file=ENV_FILE`), so a
     real token there arrives even with the env var unset. What works is an EMPTY value: an
     environment variable outranks the file, and `""` is falsy, which is what disables the
     guard. `tests/conftest.py` pins it to `""` for the whole session, and
     `tests/test_conftest_isolation.py` pins that mechanism in isolation. A symptom of
     getting this wrong is 401 on every route across many test modules, only on a machine
     whose `.env` has a token.

116. **The token is read at CALL time, not import time, and that is load-bearing.** Eight
     client modules send `X-Service-Token` through `app.http_auth.service_auth_headers()`.
     Reading `getenv` once at module import would force tests to `importlib.reload` each
     module — fragile in a page that also imports Streamlit, and it breaks when another test
     has already put a fake `streamlit` in `sys.modules`. Reading inside the function keeps
     the header correct for whatever environment the call actually runs in.

117. **`uv run ruff` is a narrow gate on purpose.** The ruleset is `E9,F63,F7,F82` (syntax,
     real bugs, undefined names) because the default set reports ~400 pre-existing findings
     and a CI gate that is red on the first run gets disabled, not fixed. Widening it is its
     own change, with a `ruff --fix` commit and a green baseline — do not widen it inside a
     feature.
