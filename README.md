# master_ai_engineering_lidr
AI Engineering Master con Lidr

A FastAPI service that turns a meeting transcription — or a typed project brief —
into a software project estimation, with three Streamlit clients:

- `streamlit_app_loader.py` — the client `docker compose` runs. Seven tabs: the typed
  `POST /api/v1/new-estimate` form (project type, detail level and output format drive
  a versioned prompt, with tokens/cost/running totals in the sidebar), a
  **Conversational session** tab over the `/sessions` endpoints (multi-turn, PDF/DOCX
  attachments, live `ProjectMetadata` panel, "New conversation"), a **Grounded
  RAG (line citations)** tab over `POST /v1/estimate/from-transcript` — per-line
  evidence, per-line sources and the citation report (its body lives in
  `streamlit_rag_tab.py`) — and an **Agentic estimate (manual loop)** tab over
  `POST /v1/estimate/agent`, which renders the estimate, the `STEP N` trace and the
  token/cost line (body in `streamlit_agent_tab.py`) — an **Estimation graph
  (LangGraph)** tab over `POST /v1/estimate/graph`, which renders the estimate, the
  node trace and the Mermaid graph and writes the run bundle to
  `exercises/session-13/` (body in `streamlit_graph_tab.py`) — and a **Live graph
  (human-in-the-loop)** tab over `POST /v1/estimate/graph/live`, which starts the
  multi-agent run, shows the proposed structure at gate 1 and the full estimation
  report — total hours, per-module subtotals, grounded ratio, reliability and weak
  points, plus a copyable Markdown version — at gate 2 and once complete, resumes it
  with approve / adjust / reject, and **saves the run bundle** (`trace.jsonl`,
  `run_state.json`, `estimate.md`, `checkpoint.txt`, `logs.txt`) to
  `exercises/session-13/runs/` (body in `streamlit_live_graph_tab.py`). It can also
  reopen a run by `estimation_id`, because a Streamlit restart drops the session — and a
  **Supervisor (multi-agent)** tab over `POST /v1/estimate/supervisor`, where the MODEL
  owns the routing: it renders the supervisor's routing history (with each decision's
  reason and whether the model or the fallback chose) and the audit trail (including
  denied tool calls), and answers the confidence-triggered review card with
  approve / adjust / reject (body in `streamlit_supervisor_tab.py`).
- `streamlit_app.py` — streams the answer token by token over SSE and tracks
  token usage and cost in the sidebar.
- `streamlit_app_estimation_api.py` — waits for the full JSON response, then shows
  the estimation with its usage inline.

`AGENTS.md` is the short orientation for anyone working on the code, and `specs/`
records why the current shape was chosen.

## Running it locally with uv

You need [uv](https://docs.astral.sh/uv/) and a `.env` in the repository root holding
at least one provider key (`DEEPSEEK_API_KEY` or `OPENAI_API_KEY`) — the service fails
its settings validation without one.

```shell
uv sync                                # create/refresh .venv from uv.lock
uv run uvicorn app.main:app --reload   # API on http://localhost:8000
uv run streamlit run streamlit_app_loader.py          # seven-tab client (typed + session + grounded RAG + agent + graph + live graph + supervisor), the one compose runs
uv run streamlit run streamlit_app.py                 # streaming client on :8501
uv run streamlit run streamlit_app_estimation_api.py  # JSON client, also :8501
uv lock --check                        # is uv.lock still in step with pyproject.toml?
```

`uv run` executes inside the project environment — there is nothing to activate. Run
the API in one terminal and a client in another. All three Streamlit apps default to
port 8501, so give the second one `--server.port 8502` if you want them side by side,
and add `--server.headless true` when no browser should open (containers, CI).

`.streamlit/config.toml` holds the Streamlit settings (`runOnSave`). Streamlit only
reads that path, not a `config.toml` at the repository root.

## Running the whole stack with Docker

`docker-compose.yml` builds one image and runs Redis, Postgres, the API and the Streamlit
client (`streamlit_app_loader.py`, the seven-tab client):

```shell
docker compose up --build      # build and start in the foreground (Ctrl-C stops it)
docker compose up -d           # same, detached
docker compose ps              # what is running, and on which host port
docker compose logs -f api     # follow one service: redis | api | postgres | streamlit
docker compose restart api     # restart a single service
docker compose exec redis redis-cli ping   # PONG
docker compose exec api pytest -q          # run the suite inside the api container
docker compose down            # stop and remove the containers
docker compose build           # rebuild after changing pyproject.toml, uv.lock or the Dockerfile
```

- **Only the UI gets a host port.** Streamlit is on <http://localhost:8501>; the API,
  Postgres and Redis are reachable only by service name inside the compose network, so
  `curl http://localhost:8000/health` from the host **fails on purpose**. That is the
  boundary spec 031 establishes, and it is checked by `scripts/smoke_test.py`.
- For a local API port (direct `curl`, `/docs`), use the dev override, which also restores
  the source bind mounts, hot reload and the database ports:

  ```shell
  docker compose -f docker-compose.yml -f docker-compose.dev.yml up
  ```

  Override the ports with `STREAMLIT_PORT`, `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT`.
- `.env` is required — both services read it via `env_file`. It is listed in
  `.dockerignore` and never copied into the image. Set `AI_SERVICE_TOKEN` there to turn on
  the service-token guard; leave it blank to leave the guard off (local development).
- **Migrations** run from `docker-entrypoint.sh` before the server starts, so a plain
  `docker run` also arrives at a migrated schema. `RUN_MIGRATIONS=false` skips them.
- The image is self-contained: `app/`, every `streamlit_*.py`, `scripts/`, `data/`,
  `alembic/` and `alembic.ini` are `COPY`ed in. The strict compose adds no source bind
  mount; only `exercises/` is mounted, because the tabs write run bundles there.
- **Build time**: `api` and `streamlit` share one `estimator:local` image, so the
  Dockerfile is built once, and the ~6.4 GB uv wheel cache lives in a BuildKit cache
  mount instead of inside the image — a lockfile change reuses the downloaded wheels
  instead of re-fetching torch/CUDA. An app-code-only edit triggers no `uv sync` at
  all. See spec 028 and `docs/operations.md` → *Build time* for the measurements, the
  `docker builder prune --filter type=exec.cachemount` reset, and the remaining CUDA
  cost.
- **Health probes** live in compose, per service, not in the Dockerfile: one image serves
  both services, so a Dockerfile `HEALTHCHECK` would probe the wrong port inside the
  Streamlit container. `docker compose ps` should show `api` and `streamlit` as `healthy`.

## The API

- `POST /api/v1/new-estimate` — the typed flow: a brief plus three choices in, the
  estimation plus its usage out.
- `POST /api/v1/estimate` — the transcription flow: JSON in, JSON out (`EstimationResponse`).
- `POST /api/v1/estimate/stream` — the transcription flow, streamed: Server-Sent
  Events with `token` frames, then one `usage` frame carrying the token counts and
  cost, then `done`. Errors arrive as an `error` frame.
- `GET /api/v1/usage` — running totals for this API process.
- `POST /sessions` — create a conversational session; returns its UUID.
- `POST /sessions/{session_id}/estimate` — multi-turn estimate from `multipart/form-data`
  (transcript plus optional PDF/DOCX attachments, and an optional `tier`); returns the
  structured estimation plus a per-turn `observation` block.
- `POST /sessions/{session_id}/estimate-acb` — the same contract run through the
  Actor-Critic-Boss loop; returns the structured estimation plus the `acb` audit trail.
- `GET /sessions/{session_id}` — session metadata, history length, anchor count, summary
  size and the last resolved audience tier (debug view).
- `POST /v1/estimate/from-transcript` — a meeting transcript in, a grounded estimate
  with per-claim citations out; `grounded=false` means the corpus had no analogue and
  the model was never called.
- `POST /v1/estimate/agent` — the hand-written agent (Session 12): a transcript in,
  the estimate plus the `STEP N` trace, the iteration count and the cost out.
- `POST /v1/estimate/stages/structure` and `POST /v1/estimate/tasks/hours` — the
  deterministic wizard (Session 13): a brief becomes a module→task tree, then each
  task gets hours from the historical-task corpus.
- `POST /v1/estimate/agent/structure` and `POST /v1/estimate/agent/hours` — the same
  two phases with the agent doing the deciding; `/hours` runs the deterministic
  consensus first and re-searches only the tasks it could not ground.
- `POST /v1/estimate/graph` — the estimation flow as a LangGraph graph (Session 13):
  five nodes over a typed state, per-run checkpointing, and a response carrying the
  `status`, the per-node trace and the Mermaid topology.
- `POST /v1/estimate/graph/live` (+ `/resume`, `/state`, `/stream`,
  `/resume-stream`, `/progress`, `/proposal`) — the same flow as a multi-agent graph
  (Session 13 live): a pipeline of specialised agents, a per-task fan-out, and two
  human gates. It pauses with `status = "awaiting_human_review"` and resumes with
  approve / adjust / reject from the checkpoint. Additive: the pre-work route above
  is unchanged.
- `POST /v1/estimate/supervisor` (+ `/{id}/resume`, `/{id}/state`) — the Session 14
  supervisor flow: the MODEL picks the next specialist at runtime (caged by a step
  budget, a legality guard and a fallback ladder), each agent holds at most one tool,
  and a confidence-triggered gate pauses for a person (`status =
  "awaiting_human_review"`) until a resume answers it. A third compiled graph beside the
  other two, sharing the checkpointer under `s14:<id>` thread ids.
- `POST /v1/retrieval/search`, `POST /embeddings/ingest`, `/embeddings/index/*` and
  `GET/PUT /api/v1/config/retrieval` — the retrieval, corpus and runtime-toggle
  surfaces, documented in their own sections below.
- `GET /health`, `GET /docs`.

### POST /api/v1/new-estimate

```json
{
  "description": "20–80000 characters describing the project",
  "project_type": "mobile_app",
  "detail_level": "medium",
  "output_format": "phases_table"
}
```

`project_type` is one of `mobile_app`, `web_saas`, `internal_tool`, `data_pipeline`;
`detail_level` is `summary`, `medium` or `detailed`; `output_format` is
`phases_table`, `line_items` or `narrative`. Those enums live in
`app/schemas/new_estimation_schema.py`, the Streamlit form imports them for its
widgets, and the prompt templates branch on them — one definition, three consumers.

The response says what came back, which prompt produced it, whether it was a replay,
and what the call used:

```json
{
  "text": "| phase | duration_weeks | …",
  "prompt_version": "v1",
  "cache_hit": false,
  "usage": {"input_tokens": 2063, "output_tokens": 812,
            "total_tokens": 2875, "cost_usd": 0.000797}
}
```

A description outside 20–80000 characters, an unknown enum value or a missing field is
a 422. If the provider call fails the endpoint answers 502
(`Upstream LLM call failed`) and logs the cause as `estimation_endpoint_error`.

### The transcription endpoints

Both take the same body:

```json
{"transcription": "at least 50 characters of meeting transcription"}
```

`transcription` is required and has a 50-character minimum — shorter text is
rejected with a 422. Token counts and cost are never part of the request: they are
produced by the LLM call and reported back (`usage` in the JSON response, the
`usage` SSE frame in the stream).

### GET /api/v1/usage

Running totals over every call this API process has served:

```json
{"calls": 3, "cache_hits": 1, "input_tokens": 6189, "output_tokens": 2436,
 "total_tokens": 8625, "cost_usd": 0.001594}
```

Read by the loader's sidebar. See "Cache, cost and the running total" below for what
it does and does not survive.

### Conversational sessions

The Session-5 flow keeps a conversation in process memory, so a later turn can refine
an earlier estimation. `streamlit_app_loader.py` exposes it in a **Conversational
session** tab: the page creates a session on load and keeps its id in
`st.session_state`, sends the transcript plus optional attachments, renders the
structured result, shows the live `ProjectMetadata` panel, and offers a **New
conversation** button. The original typed form is still there in its own tab.

```
POST /sessions
→ 201 {"session_id": "8f3c…"}

POST /sessions/8f3c…/estimate        (multipart/form-data)
  transcript      text   (20–80,000 chars)
  project_type    mobile_app | web_saas | internal_tool | data_pipeline
  detail_level    summary | medium | detailed
  output_format   phases_table | line_items | narrative
  attachments     zero or more .pdf / .docx files (optional)
→ 200 {
    "result": {"summary": "…", "confidence_pct": 80,
               "phases": [{"name": "Discovery", "duration_weeks": 1,
                           "cost_eur": 500, "summary": "…"}],
               "total_duration_weeks": 1, "total_cost_eur": 500},
    "prompt_version": "v2",
    "cache_hit": false
  }
```

The answer uses the dedicated `StructuredEstimationResponse` schema — the free-text
`/new-estimate` response is a different shape on purpose. Errors map to `404` (unknown
session), `400` (input guardrail: moderation, prompt injection or PII), `415`
(unsupported attachment), `422` (unreadable attachment or a bad form field) and `502`
(upstream LLM failure).

**Attachments — Path B.** The brief allowed either a provider Files API (Path A) or
local extraction (Path B); we chose **Path B**. The service extracts the text with
`pypdf` / `python-docx` and fences each document into the transcript
(`--- attachment: <filename> --- … --- end attachment ---`) before the prompt is
rendered. That keeps the flow provider-agnostic (the Files API differs per provider,
and DeepSeek — our default — has none), needs no extra storage or cleanup, and makes
the attachment path testable without a network call. The cost is fidelity: a scanned
or image-only PDF yields no text, and very large documents are truncated to
`MAX_ATTACHMENT_CHARS`.

**Metadata — heuristic, with an LLM fallback.** After each turn the service refreshes
`ProjectMetadata` with `app/sessions/heuristics.py`: regexes for the project name and
team size, a curated technology vocabulary, and `agreed_scope` set to the latest
non-empty estimation summary. The heuristic was chosen over an LLM-only extractor
because it is cheap (no second billed call per turn), synchronous and deterministic,
which also makes it easy to test. When it finds no project name, team size or
technology for a turn, the narrow LLM extractor (`metadata_extraction/v1/`) runs as a
fallback; set `METADATA_LLM_FALLBACK=false` to turn that off.

**The window.** `ConversationHistory` keeps the last `MAX_CONVERSATION_TURNS` user/
assistant pairs (default 6) and drops the oldest ones. The system prompt is never
stored: it is regenerated from the current `ProjectMetadata` every turn and prepended
by `to_messages(system_prompt=...)`, so it is always present and always current.

Sessions live in the API process's memory: a restart or a second worker loses or
forks them. That is a known limit of the exercise, not a bug.

## Embeddings and semantic search (Sessions 7–8)

`app/embedding_pipeline/` turns normalized budget JSON into vectors **and now
persists them in Postgres + pgvector**, so a corpus can be searched instead of
re-embedded on every request.

**Chunking is structural.** One budget component becomes exactly one chunk. Each
chunk's text is prefixed with a contextual header (project summary, sector, year,
main technology) so a component like "Authentication backend" never loses which
client it belongs to. No overlap and no fixed-size splitting: an oversized
component is surfaced through `token_count`, not silently cut.

**Embedding is batched.** `OpenAIEmbedder` calls `text-embedding-3-small` with up
to 100 chunks per request and retries only rate limits (1s/2s/4s).

```shell
POST /embeddings/ingest
{"source_path": "data/budgets_sample.json::BUD-2024-001",
 "document_type": "historical_budget",
 "content": <Budget>,
 "pseudonymize": false}
→ 200 {"document_id": 1, "chunks_created": 4,
        "embedding_dimension": 1536, "ingestion_time_ms": 412,
        "entities_pseudonymized": 0}
→ 409 {"detail": "Document already ingested", "document_id": 1}
```

**`pseudonymize` is optional and off by default.** Set it to `true` and every
chunk's text is passed through the PII pseudonymizer *before* it is embedded, so
names, emails, phone numbers, locations, budget ids and client codes never reach
Postgres in plaintext. Design notes:

- It changes the stored text, therefore the embeddings and the search distances.
  That is why it is opt-in: flipping it on for an existing corpus silently
  invalidates every vector you stored without it.
- `chunk_id` and `metadata` are **not** touched, so a pseudonymized hit is still
  traceable to its budget and component.
- Pseudonyms are **stable**: the same value yields the same pseudonym across
  requests and processes (seeded from an HMAC of the value plus
  `PSEUDONYM_HASH_SALT`). Rotating the salt changes all of them.
- It is **strict boolean** — `"yes"` is a 422, not a guess.
- It **fails closed**: if the flag is set and the pseudonymizer cannot run, the
  request is refused (`503`) and nothing is written. It never falls back to
  storing plaintext.

```shell
# bash: same request with the flag on
curl -s -X POST http://localhost:8000/embeddings/ingest \
  -H 'Content-Type: application/json' \
  -d '{"source_path":"x::1","document_type":"historical_budget",
       "content":{...},"pseudonymize":true}'
```

One request is **one document**, written with its chunks in a single transaction:
if the embeddings API fails, nothing is committed and no orphan `documents` row
survives. The `409` body is top-level, not nested under `detail` — the one
deliberate exception in the API.

### Session 10 retrieval: hybrid search and reranking

`POST /v1/retrieval/search` is the query-time pipeline; it replaces the retired
Session-8 `/search` route. Same corpus, `top_k` 1–50 (default 10), plus `recall_k`
1–200 and two switches — `search_mode: "vector" | "hybrid"` and
`rerank: true | false` — defaulting to `RETRIEVAL_SEARCH_MODE=vector` and
`RERANKER_ENABLED=false`. Hybrid fuses the vector and full-text branches with RRF
(`RRF_K=60`); reranking runs a cross-encoder over `RETRIEVAL_RECALL_TOP_K=50`
candidates and keeps `RERANK_TOP_N=5`. `rerank=true` downloads ~120 MB of weights
on first use and returns `502` if the model cannot load.

```shell
POST /v1/retrieval/search
{"query": "REST API with OAuth authentication for fintech sector", "top_k": 5}
→ 200 {"chunks": [{"chunk_id": 156, "document_id": 12,
                   "budget_id": "BUD-2024-001", "component_id": "AUTH-001",
                   "chunk_type": "budget_component", "content": "...",
                   "sector": "finance", "project_year": 2024,
                   "distance": 0.231, "rank": null, "source": "vector"}],
        "search_mode": "vector", "rerank": false,
        "candidates_evaluated": 5, "search_time_ms": 87,
        "low_confidence": false}
```

`distance` is cosine **distance** (lower = more similar); it is `null` on a
lexical-only hit, and `source` says which branch produced the chunk. An empty
corpus is a `200` with `chunks: []` and `low_confidence: true`.

```shell
docker compose exec api python -m app.generation.rag.retrieval.verify_reranker  # gate: exit 0 = ready
uv run python scripts/eval_retrieval_s10.py                                    # four configs: A/B/C/D
```

### Four schema decisions worth defending

- **Two tables, not one.** A budget produces N chunks: a real one-to-many. One
  table would duplicate document metadata in every row. With `ON DELETE CASCADE`,
  deleting a budget removes its chunks; `documents` owns provenance, `chunks`
  owns vectors.
- **`metadata` as JSONB, not columns.** Stable fields are typed columns; whatever
  the chunker enriches (sector, technologies, hours) goes to JSONB behind a GIN
  index, queryable without a migration per new key.
- **Cosine, not L2 or inner product.** OpenAI embeddings are normalized so the
  ranking is equivalent; cosine matches the RAG literature and, concretely, the
  `vector_cosine_ops` operator class of `ix_chunks_embedding_hnsw`. An
  operator/index mismatch makes Postgres ignore the index **silently**.
- **HNSW index (Session 9).** `chunks.embedding` is indexed with HNSW
  (`m = 16`, `ef_construction = 128`), and `ChunkStore.search` sets
  `hnsw.ef_search = 40` per transaction. At 17 budgets / 60 chunks the planner
  still picks the sequential scan — 60 rows are cheaper to scan than to walk a
  graph — so force `SET enable_seqscan = off` to see the index path.

`vector(1536)` is hard-coded because changing it means re-embedding the corpus.
`embedding` is nullable so an "insert now, embed later" path stays open.

### Requirements

The vector store needs **Postgres** (`pgvector/pgvector:pg16`, already in
compose) and **`OPENAI_API_KEY`**. A SQLite `DATABASE_URL` keeps every other flow
working; `/embeddings/ingest`, `/v1/retrieval/search` and
`/v1/estimate/from-transcript` return the generic 500 instead of failing with a
schema error.

With the 17-budget sample: **60 chunks, 5,970 tokens** — one document per budget.

```shell
docker compose up -d
docker compose exec api alembic upgrade head     # applies on boot too
docker compose run --rm api python scripts/query_examples.py
```

`scripts/query_examples.py` ingests the corpus (idempotent: already-present
budgets answer 409 and are skipped) and runs the five query angles from the
brief. Its real output against the sample corpus is in
[`output_examples.txt`](output_examples.txt).

### Session 10 estimation: transcript to grounded estimate

`POST /v1/estimate/from-transcript` closes the loop between the corpus and an
estimate. It reformulates the transcript into an English search query, retrieves
with a distance floor, assembles the chunks into `<source>` blocks, generates one
estimate, and validates every citation against the ids that actually reached the
prompt (one corrective retry).

```shell
POST /v1/estimate/from-transcript
{"transcript": "…100–50,000 characters…", "top_k": 5, "idempotency_key": "req-42"}
→ 200 {"estimate": {"summary": "…", "
                   "modules": [{"name": "Authentication", "estimated_hours": 120,
                                "tasks": [{"name": "OAuth 2.0 backend",
                                           "estimated_hours": 120,
                                           "rationale": "…", "grounded": true,
                                           "sources": [{"chunk_id": 7,
                                                        "document_id": 1,
                                                        "evidence": "OAuth 2.0 authentication backend — 120 hours."}]}]}],
                   "total_hours": 120, "citations": [...],
                   "confidence_pct": 72, "grounded": true},
        "query": {"summary": "…", "search_query": "…", "confidence": 0.8,
                  "source": "llm"},
        "chunks": [...], "retrieved": 5, "cached": false,
        "validation_retries": 0, "pipeline_ms": 4210,
        "citation_report": {"total_lines": 4, "grounded_lines": 3,
                            "dangling_lines": 0, "insufficient_lines": 1,
                            "verified_citations": 5, "dangling_citations": [],
                            "lines": [...]}}
```

- **Every line carries its own evidence, or admits it has none.** A `grounded`
  task names the `chunk_id`, the `document_id` and a verbatim `evidence` span. An
  ungrounded one has `estimated_hours: null`, no sources, and a `rationale` naming
  what is missing — the schema rejects the alternatives, so a line can neither
  invent hours nor cite evidence it was not shown.
- **`citation_report` is the audit.** It separates grounded, dangling (an id that
  was never retrieved) and insufficient lines, and `dangling_citations` is the
  sorted union across line and estimate level. A dangling citation triggers one
  corrective retry; a second one is a 502.
- **`grounded=false` is an answer, not an error.** No chunk came within
  `RETRIEVAL_DISTANCE_THRESHOLD=0.65` (an upper bound on cosine distance), so the
  model was never called: no modules, no hours, `citations=[]`, `confidence_pct=0`,
  an all-zero report.
- **The floor is the chain's, not retrieval's.** `/v1/retrieval/search` still
  returns the nearest chunks when nothing is relevant.
- **Citations are checked against `sources_of(context)`**, so a chunk dropped for
  the 3,000-token budget cannot be cited. Failure after the one retry is a 502.
- **Idempotency is in-process.** A replay with the same key returns
  `cached=true` and the stored `pipeline_ms`; a restart forgets it.
- Each step is also callable alone: `POST /v1/estimate/stages/reformulate`,
  `/retrieve`, `/assemble`, `/generate` — stateless, for debugging.- **The Streamlit client has a tab for it.** `streamlit_app_loader.py` → *Grounded
  RAG (line citations)* renders the module/task table, the per-line sources and
  the citation report, which is how the feature is accepted by hand.
- **Verification** is `scripts/demo_verify_citations_s11.py` (`--offline` for the
  reproducible acceptance demo, `--live` for a real run), and the generation-quality
  baseline is measured with RAGAS — see
  [`session11_report.md`](session11_report.md).

## Session 12 — the hand-written agent, and the quality stages behind it

A fixed pipeline (reformulate → retrieve → generate) cannot know how many budget
searches a transcript needs. A brief that mixes a business backend, an ERP
integration and a mobile app needs one search per component, and the right number is
only visible after reading it. `POST /v1/estimate/agent` therefore hands the
transcript to a **manual reason → act → observe loop** that decides for itself and
returns the estimate *plus its trace*.

```shell
curl -s localhost:8000/v1/estimate/agent -H 'content-type: application/json' \
  -d '{"transcript": "...at least 100 characters..."}'
# -> {"estimate": {...} | null,
#     "trace": {"steps": [{"step": 1, "reasoning_summary": "...", "tool": "search_budgets",
#                           "tool_args": {...}, "observation": "..."}]},
#     "iterations": 7, "stopped_reason": "completed", "message": null,
#     "usage": {"tokens_in": 26425, "tokens_out": 3725, "cost_usd": 0.014056}}
```

- **Three tools, flat `strict: true` schemas.** `search_budgets` **wraps** the
  Session-9/10 `retrieve()` — it does not re-implement retrieval. `calculate_estimate`
  is pure arithmetic: the median of the reference hours plus a flat contingency, and
  a component with no references costs `0` and is flagged rather than invented.
  `validate_estimate` runs the S4-style guardrails over the finished estimate.
- **The loop is hand-written.** One `responses.create` per turn, a
  `function_call_output` per call echoing the same `call_id`, chained with
  `previous_response_id`, stopping on a turn with no tool call or at
  `max_iterations`. It is the one place in this repo that talks to a provider without
  `LLMWrapper`, on purpose: seeing the loop is the point.
- **`stopped_reason` says how it ended** — `completed`, `out_of_scope`,
  `max_iterations` or `no_final_estimate` — so a truncated run is never mistaken for
  a finished one. **An estimate needs evidence**: if no `search_budgets` call
  returned a single historical budget, the run stops as `out_of_scope` with
  `estimate: null` and a `message` explaining why — a transcript about a house or a
  factory line gets a refusal, not an invented table of hours. It is a `200`: the
  refusal is an answer, not a transport error.
- **`usage` is priced, not guessed.** The output tokens are OpenAI's; the cost comes
  from `MODEL_COSTS` (`gpt-5-mini` at `0.25`/`2.00` per 1M, `gpt-5` at `1.25`/`10.00`).
  Agent spend still does not reach `GET /api/v1/usage`, which reads the in-process
  ledger.
- **Run it from the CLI:** `scripts/run_agent_s12.py <transcript> [--model] [--effort]
  [--max-iterations] [--out]`. The deliverable trace for the complex transcript is
  committed at `exercises/session-12/example_trace_complex.txt`.
- **The Streamlit client has a tab for it.** *Agentic estimate (manual loop)* posts
  to the endpoint and renders the estimate table, the `STEP N` trace and the
  token/cost line.

**Quality stages (Session 11 live parity).** Three additions sit behind the
`GET/PUT /api/v1/config/retrieval` toggles:

- **`estimated_hours` on every retrieved chunk.** `POST /v1/retrieval/search` chunk
  objects now carry the hours the corpus recorded (`null` when it recorded none).
- **Context augmentation** compresses each source and edge-loads the order (best
  first *and* last) before assembly. It preserves every id, so citations stay valid.
- **A semantic hallucination gate.** `verify_citations` proves a cited chunk was
  retrieved; the gate proves the number is *supported* by it — a deterministic median
  anchor plus one batched judge call per estimate. `POST
  /v1/estimate/stages/verify` runs it alone (`use_judge=false` for the free half). A
  degraded line drops `confidence_pct` to 40.
- **Corpus expansion** without a script: `POST /embeddings/index/runs` (202 + job),
  `GET /embeddings/index/jobs/{id}`, `GET /embeddings/index/stats`.

See [`session12_report.md`](session12_report.md) for the live runs (two CLI runs and
one through the UI, ~$0.03 total) and the mutation-gate numbers.

[`arquitectura-actual.md`](arquitectura-actual.md) is the Session-9 diagnosis that
motivated this: a raw transcript traced through the retrieval route, and the
places it dead-ended. It is history now; the modules it proposed exist. The other
Session-9 change — the query bound, 2,000 → 20,000 characters (`MAX_QUERY_CHARS`)
— still lives on `/v1/retrieval/search`. See
[spec 014](specs/014-session-9-prework-trace.md) and
[spec 017](specs/017-session-10-grounded-estimation.md).

## Session 13 — the estimation flow as a LangGraph graph

Session 12's loop is a `while` over the Responses API. Session 13 makes the same flow
an explicit graph inside the service: five typed nodes, a shared state with
accumulator reducers, a Postgres checkpointer, and one Logfire span per node. The
external contract does not change — transcript in, estimate plus `status` out.

```
START → extract_requirements → classify_components → search_budgets
      → generate_estimate → validate_and_consolidate → (conditional) → END
```

```shell
curl -s localhost:8000/v1/estimate/graph -H 'content-type: application/json' \
  -d '{"transcript": "...at least 100 characters...", "estimation_id": "demo-1"}'
# -> {"estimation_id": "demo-1", "checkpointer": "postgres", "status": "validated",
#     "estimate": {...}, "node_events": [...], "graph_mermaid": "flowchart TD...",
#     "duration_ms": 8421}
```

- **The substrate it stands on.** Per-task hours need a task-granular corpus, so
  `scripts/build_task_corpus.py` generates `data/task_corpus.json` (14 budgets →
  155 tasks, seeded and deterministic) and ingests it as `historical_task` chunks in
  the same `chunks` table. `app/generation/rag/task_hours.py` turns each task's nearest
  neighbours into hours by distance-weighted consensus; when the neighbours disagree,
  `quality/synthesis.py` reports an `HourRange` instead of a false point.
- **Hours, not engineer-days.** The product's unit is hours (`total_hours` on the
  grounded estimate), so the graph speaks hours throughout.
- **The trace survives without a token.** Each node appends a `NodeEvent` to the
  `events` accumulator, so `trace.jsonl` and the UI work whether or not Logfire is
  configured.
- **The deliverable.** `scripts/run_graph_s13.py` runs the graph and writes a bundle
  into `exercises/session-13/runs/`: `logs.txt`, `run_state.json`, `trace.jsonl`,
  `graph.mmd`, `graph.dot`, `run_path.mmd`, `run_report.md`, `checkpoint.txt`. The
  fifth Streamlit tab (**Estimation graph (LangGraph)**) does the same.

See [`session13_report.md`](session13_report.md) and specs
[024](specs/024-session-13-task-corpus-and-hours.md),
[025](specs/025-session-13-agent-live-parity.md),
[026](specs/026-session-13-langgraph-flow.md),
[027](specs/027-session-13-graph-ui-and-artifacts.md),
[029](specs/029-session-13-live-graph.md).

### Session 13 live — two human gates, side by side with the graph above

The graph above runs start to finish unattended. The live flow is the same estimation
re-expressed as a pipeline of specialised agents with **two pauses for a person**:

```
classifier → structure → GATE 1 (approve the module→task tree)
          → Send fan-out over per-task hours → recovery join
          → analysis → GATE 2 (validate the estimate) → optional proposal → END
```

It ships **beside** the pre-work graph, not on top of it: `POST /v1/estimate/graph`
and the fifth tab are unchanged, and the live routes mount at `/v1/estimate/graph/live`
with their own thread namespace (`s13l:<id>`) on the same Postgres checkpointer.

```shell
# START -> pauses with status="awaiting_human_review" and the proposed structure
curl -s localhost:8000/v1/estimate/graph/live -H 'content-type: application/json' \
  -d '{"transcript": "...at least 100 characters..."}'
# RESUME gate 1 (approved), then gate 2 (validated) -> completed
curl -s localhost:8000/v1/estimate/graph/live/<id>/resume \
  -H 'content-type: application/json' -d '{"decision":{"approved":true}}'
curl -s localhost:8000/v1/estimate/graph/live/<id>/resume \
  -H 'content-type: application/json' -d '{"decision":{"validated":true}}'
```

- **The pause is durable.** State lives in the checkpoint, so a run survives an API
  restart mid-pause; `GET …/state` reads it back and resuming a finished run is a 409.
- **The deliverable is an estimation, not a table.** The sixth tab
  (**Live graph (human-in-the-loop)**) renders the proposed structure at gate 1 and,
  at gate 2 and on completion, the estimation report — headline metrics, per-module
  subtotals, grounded ratio, reliability, weak points — plus a copyable Markdown
  version. It can reopen a run by `estimation_id` after a Streamlit restart.
- **The recorded trace.** `scripts/run_graph_s13.py --live --decision approve` walks
  both gates unattended and writes `exercises/session-13/demo_ciclo_completo_run.txt`.
- **Auditable.** Every agent action and every gate decision is a `structlog` event, so
  `docker compose logs api` reconstructs the run.

### Test transcripts for the grounded-estimation tab

The five briefs below are the golden generation set
([`evals/golden_generation_s11.json`](evals/golden_generation_s11.json)) — the same
inputs the RAGAS baseline in [`session11_report.md`](session11_report.md) was
measured on, so a run here can be compared against a recorded result. Paste one
into *Grounded RAG (line citations)* with `top_k` 5 and search mode / rerank on
`auto`. The sixth is the short brief `scripts/demo_verify_citations_s11.py --live`
uses; it is the best demonstration of the `insufficient` behaviour.

All six clear the endpoint's 100-character minimum. The corpus is
data/budgets_sample.json (17 budgets, 60 chunks); the relevant budgets named for
each brief are the ones an expert would read, which is also how the retrieval
golden set grades them.

**Q1 — mobile banking** (relevant budgets: BUD-2024-001, BUD-2024-003)

```text
We are a mid-sized retail bank in Spain and we want to launch a mobile banking application next year. The customer app is the priority; an internal back office is out of scope for now. The app must let customers log in with email and password plus a one-time code, enrol a device for biometric login, and view their accounts and movements. Because we operate in the EU we have to comply with PSD2: third-party providers must be able to read account information and initiate payments under the Berlin Group specification, with strong customer authentication and a consent screen where the customer grants and revokes access per provider. Internally we need a transaction ledger that records every movement in double entry, keeps a running balance per account, and can regenerate a monthly statement. Our core banking platform is a thirty-year-old COBOL batch system that only speaks SOAP, so something has to translate between the new API and the old one. We also need push notifications for balance changes and security events, and an audit trail the regulator can inspect. Delivery should be around eight months with a team of four backend engineers, one mobile engineer per platform and one QA. Please give us a fixed-price estimate broken down by module, and tell us how confident you are.
```

**Q2 — headless commerce** (relevant budgets: BUD-2024-005, 006, 007, 017)

```text
We are a consumer brand selling our own products online and we want to rebuild our shop as a headless storefront. Today the site is a monolithic template that cannot be reused across channels, so the next version must expose the catalog and checkout through APIs and let a separate frontend consume them. Scope for the first release: a product catalogue with categories, variants, prices in three currencies, faceted search and stock availability; a shopping cart that survives a page reload and supports vouchers; a checkout that hands payment to our existing provider and returns an order confirmation; a recommendation strip on the product page and in the cart that suggests related items based on what other customers bought; and a storefront front end that is fast, server rendered for search engines and works on mobile. We are not building a marketplace: there is one seller, us, and no vendor onboarding, payouts or split orders. Delivery is with a team of three full-stack engineers and a designer, over four months, using Node.js and React, with Postgres and Redis. We would like the estimate split by module with the assumptions listed, plus the confidence level you attach to it.
```

**Q3 — telemedicine** (relevant budgets: BUD-2024-009, BUD-2024-010)

```text
We are a private clinic group with four sites and we want a telemedicine platform. Patients should be able to book, reschedule and cancel appointments with a specific clinician, see available slots, and receive an email and SMS reminder before the visit. When the appointment is a video consultation, the patient joins from the browser without installing anything: there must be a waiting room, the clinician starts the call, notes are written during or after the session, and the patient has to give explicit consent before the call is recorded. The platform must integrate with our hospital EHR: we use HL7 FHIR R4, and patient demographics, encounters and clinical documents must be exchanged in both directions with terminology mapping to our own code system. Clinical records need an immutable audit trail of who accessed which record and when, plus GDPR consent capture per patient. We do not need remote monitoring of wearables in this phase. The stack we would like is Python with Django, PostgreSQL and WebRTC for video. Timeline is five months with three backend engineers, one frontend engineer and a part-time clinical analyst. Please estimate by module and state your assumptions.
```

**Q4 — industrial IoT** (relevant budgets: BUD-2024-013, BUD-2024-015)

```text
We run a factory with about two hundred machines and we want a predictive maintenance platform. Each machine already has PLCs and sensors producing vibration, temperature, pressure and cycle counts; today the data is only used by the plant SCADA for live display and nothing is stored long term. We need a platform that ingests machine telemetry continuously, keeps it in a time-series store with edge buffering for network outages, and handles out-of-order and duplicated messages. On top of that, we need models that detect anomalies and estimate the remaining useful life of critical components, so maintenance can be scheduled before a breakdown instead of after it. Operators should see alerts overlaid on the dashboards they already use rather than a new screen they have to learn, so a read-only integration with the existing SCADA is required, and the maintenance team needs a worklist of machines at risk with the reason the model flagged them. The plant network is segmented and has no outbound internet, so everything must run on-premises. Roughly two hundred machines, about fifty signals per machine, and a one-second sampling rate on the critical ones. Delivery over six months with two backend engineers, one data engineer and one ML engineer; stack preference is Python with FastAPI, MQTT and TimescaleDB. Please give us a per-module estimate and the confidence you attach to it.
```

**Q5 — real-time payments gateway** (relevant budgets: BUD-2024-003, BUD-2024-001)

```text
We are a payments company and we want to build our own real-time payments gateway instead of renting one. The gateway receives payment authorisation requests from our merchant clients over a REST API, validates them, applies fraud rules and forwards them to the acquirer, then captures and settles. Volume expectation is around two hundred requests per second at peak with sub-second latency, and every request carries an idempotency key because our merchants retry aggressively. Fraud screening has to run inline on the authorisation path, before the acquirer call, using velocity rules over the last few minutes per card and per merchant plus a gradient-boosted model our data team will train; the decision must come back in under fifty milliseconds and every decision must be explainable to the merchant. We also need reconciliation: settlement files arrive from the acquirer every night and must be matched against our own records in three-way reconciliation, with an exception queue for mismatches. Underneath everything sits a double-entry ledger with idempotent writes and an audit trail, because finance refuses to operate without one. A merchant-facing dashboard for searching transactions, issuing refunds and tracking payouts is included in this phase. Stack is Java with Spring Boot, Kafka, PostgreSQL and Redis; delivery is seven months with four backend engineers and one frontend engineer. Please estimate module by module and be explicit about confidence.
```

**Short brief — the `insufficient` demonstration.** Expect six lines: four grounded
(120 h, 160 h, 140 h, 60 h from BUD-2024-001) and two `insufficient` with
`hours=null` — the Python backend and the React Native client, because every
retrieved chunk is a Ruby on Rails budget. That refusal is the feature: before
Session 11 a figure would have appeared there, attached to a budget that does not
cover the work.

```text
Discovery call with a neobank. They need a mobile banking application with an OAuth 2.0 authentication backend, PSD2 open banking connectors to third-party banks, strong customer authentication on logins and payments, and a transaction ledger that records every movement. Push and email notifications for transactions are also in scope. The stack is a Python backend with a React Native app. PSD2 compliance is non-negotiable: this is the regulated EU financial sector.
```

### Sanity check: `scripts/compare.py`

Still useful for the embedding model itself: it embeds two texts and prints their
cosine similarity, computed with the standard library (no NumPy). Recorded
results for the three required pairs live in
`app/embedding_pipeline/SANITY_CHECK.md` (A 0.5957, B 0.1920, C 0.5407).

```shell
uv run python scripts/compare.py \
  --text-a "OAuth 2.0 authentication backend for fintech" \
  --text-b "JWT-based authorization service for banking app"
```

### Chunking lab: eight strategies, one interface

`app/embedding_pipeline/chunking/` puts eight chunkers behind one `Chunker` ABC
so the structural default can be measured against alternatives instead of
asserted. Nothing here is persisted — it is an analysis surface.

| Strategy | What it does | Ingestion cost |
| --- | --- | --- |
| `structural` | One component = one chunk, with the contextual header. The ingest default. | free |
| `fixed_size` | 512-token window, 80 overlap. The degenerate baseline. | free |
| `recursive` | Separator hierarchy: blank line → line → sentence → word. | free |
| `sentence_window` | Index a sentence, carry ±2 sentences in `metadata.window_text`. | free after the NLTK download |
| `hierarchical` | Parent (whole budget) + child (component) levels linked by `parent_chunk_id`. | free |
| `semantic` | Cut where consecutive-sentence similarity drops. | one embedding pass |
| `propositional` | An LLM decomposes each component into atomic propositions. | one LLM call per component |
| `contextual_retrieval` | A Claude call situates each chunk in its parent budget, prompt-cached. | one LLM call per component |

```shell
POST /embeddings/compare
{"budgets": [...], "queries": ["OAuth authentication"], "strategies": ["recursive"], "top_k": 3}
→ 200 {"stats_per_strategy": {...}, "queries_per_strategy": {...}}
```

`400` for an unknown strategy, `500` when a requested strategy's provider key is
missing, `422` on the body. Five of the eight strategies call no provider:

```shell
uv run python scripts/compare_chunkers.py \
  --strategies structural,fixed_size,recursive,sentence_window,hierarchical --show-stats
```

`--strategies all` adds the three that bill (`semantic`, `propositional`,
`contextual_retrieval`). To regenerate the recorded report — the exact command
used for the file below, ~$0.0075 and two minutes without an Anthropic key:

```shell
uv run python scripts/compare_chunkers.py --strategies all --queries all \
  --show-stats --show-cost --output app/embedding_pipeline/COMPARISON_REPORT.md
```

The result is [`app/embedding_pipeline/COMPARISON_REPORT.md`](app/embedding_pipeline/COMPARISON_REPORT.md):
seven strategies over 17 budgets, with corpus statistics and the top-3 chunks per
query. `contextual_retrieval` is listed there as **not run** because this
deployment has no `ANTHROPIC_API_KEY`; adding one completes the table.

`--models small-1536,small-768` compares Matryoshka embedding dimensions. It is
wired but **not used** for the stored corpus: the pgvector column is fixed at
`vector(1536)`, so a trimmed vector could not be persisted.

## Session 14 — the supervisor: the model owns the routing

The graph above executes an order written in code. Session 14 moves the control flow to
the model: a **supervisor** reads the state and picks the next specialist at runtime,
each specialist holds at most one tool, and a gate pauses for a person when the estimate
is not trustworthy.

```
        START → supervisor ──Command(goto)──┬─→ requirements_extractor ─┐
                ↑                           ├─→ budget_searcher ────────┤
                └──── static return edges ───┼─→ estimate_generator ─────┤
                                            └─→ coherence_validator ────┘
                                            └─→ human_review_gate → END
```

The five `supervisor → {agents, gate}` hand-overs are **not in the graph definition**:
`Command(goto=...)` draws them at runtime.

- **Least privilege, enforced.** `AGENT_PRIVILEGES` maps each agent to its allowlist —
the extractor to nothing, the searcher to `search_budgets`, the generator to
`calculate_estimate`, the validator to `validate_estimate`. `guarded_dispatch` checks it
**before** executing, so a denied call never reaches the tool.
- **The router is caged.** Three deterministic brakes decide whether the model's choice
survives: a step budget, a legality guard (inputs exist, the agent has not acted) and a
fallback ladder. The graph finishes correctly with the LLM completely broken.
- **It pauses on a signal, not a schedule.** Any of: confidence below
`SUPERVISOR_CONFIDENCE_THRESHOLD`, a component outside its references' range, or fewer
than `SUPERVISOR_MIN_GROUNDED_RATIO` of components with any precedent. The confidence is
computed deterministically — the model's own label cannot carry an ungrounded estimate
past the gate.
- **Auditable.** Every decision is in `routing_history` with its reason and `source`
(`llm` / `fallback` / `limit`); every action, denied ones included, is an
`agent_contributions` row and an `agent_action` log event.

```shell
# START -> runs to the gate; status reads awaiting_human_review when it trips
curl -s localhost:8000/v1/estimate/supervisor -H 'content-type: application/json' \
  -d '{"transcript": "...at least 100 characters..."}'
# RESUME with the human's decision
curl -s localhost:8000/v1/estimate/supervisor/<id>/resume \
  -H 'content-type: application/json' -d '{"decision":"approve"}'
```

Unlike the Session-13 gates, this one does not always fire: a well-grounded estimate
runs unattended and completes. The seventh Streamlit tab (**Supervisor (multi-agent)**)
shows the routing history, the audit trail and the review card; a completed run saves
its bundle to `exercises/session-14/runs/`.

Two traces are committed in `exercises/session-14/`: `example_run_edge_case.txt` (a real
billed run — the gate tripped at 0.229 and a human approved) and
`automated-mocked-test-20261207.txt` (the automated e2e with the **human** mocked:
`scripts/run_supervisor_s14.py --scripted`, free and reproducible offline). Spec
[030](specs/030-session-14-supervisor.md).

## Data ingestion (Session 7, extension)

`app/ingestion/` turns a corpus of historical documents into clean, validated,
pseudonymized `Document`s, under the control of a versioned catalog. It is not
part of the Session-7 brief; it is the reference project's data-driven phase,
added here on request.

**The catalog is the trust boundary.** `data/catalog/catalog.yaml` lists every
source with a quality score, a sensitivity assessment and an explicit decision:
`include`, `review` or `exclude`. Anything that is not `include` is rejected, and
the rejection carries the written reason.

```shell
POST /api/v1/ingestion/runs
{"source_name": "presupuestos_json"}
→ 202 {"job_id": "<uuid>", "source_name": "presupuestos_json", "status": "pending"}

GET /api/v1/ingestion/jobs/{job_id}
→ 200 {"status": "completed", "documents_count": 3, ...}
```

Unknown source → `404`. A `review` or `exclude` source → `400` with the decision
and its reason. The run itself is a background task; poll the job for its status.

**The run does more than parse.** In order: catalog check → load → parse → clean
and validate the raw JSON records → drop discarded and quarantined rows →
pseudonymize when the catalog marks the source `has_pii` → count. That ordering is
deliberate: the reference project shipped cleaning and pseudonymization as demos
that never touched real data.

With the seed corpus: 6 records parsed → 5 rows after dedup → **3 documents**;
the negative-amount budget is discarded, the `TBD` client row is quarantined, and
9 PII entities are pseudonymized.

**Storage.** Ingestion writes two tables, `ingestion_jobs` and
`pseudonym_mappings`; the parsed `Document`s themselves are counted, not stored.
The vector store is a separate concern — see the embeddings section above for
`documents` and `chunks`, which *are* persisted.

Compose runs Postgres (`pgvector/pgvector:pg16`, host port 5433). Outside compose
`DATABASE_URL` defaults to a SQLite file at `var/estimator.db`, so the test suite
and a plain `uvicorn` run need no database — but the vector endpoints are
Postgres-only and return a generic 500 on SQLite.

```shell
uv run alembic upgrade head          # four application tables on Postgres (the graph checkpointer adds its own three)
uv run python -m app.ingestion.architecture   # CAG vs RAG decision, for Proyecto 2
```

**PII ships with the Spanish model.** `es-core-news-md` is a pinned dependency
(a wheel from the spaCy model releases, declared in `pyproject.toml`), so
`uv sync` and the image build install it — there is no manual download step.
If it is ever missing, the service falls back to a regex analyzer that finds
emails, budget ids and client codes but **not person names**. Set
`PII_ANALYZER_MODE=presidio` to fail closed instead of degrading.

Redaction is deliberately narrow: only `PERSON`, `EMAIL_ADDRESS`,
`PHONE_NUMBER`, `LOCATION`, `BUDGET_ID` and `CLIENT_CODE` are replaced. Dates,
amounts and phases are left intact — they are the data the estimator reads, not
personal identifiers.

**Database.** Compose runs Postgres and applies migrations on boot:

```shell
docker compose up -d postgres
docker compose exec api alembic upgrade head     # done automatically on api start
```

To replay the repository tests against Postgres instead of SQLite:

```shell
$env:TEST_DATABASE_URL="postgresql+psycopg://estimator:estimator@localhost:5433/estimator"
uv run pytest tests/test_ingestion_persistence.py tests/test_ingestion_postgres.py -q
```

## Memory, audience tiers and Actor-Critic-Boss (Session 6)

Three features extend the conversational flow past the plain sliding window.

**Hybrid memory compression** (`app/sessions/compression/`). Across many turns an
early commitment would fall out of the window and be lost. Instead, when the window
overflows the policy peels the oldest pair and:

- sends the user turn to the **anchor detector** — a curated regex set (NDA, signed
  contract, frozen scope, locked budget, compliance, hard deadline) that promotes both
  messages into `history.anchors`, which are never evicted (`ANCHOR_DETECTION_MODE=llm`
  swaps the regex for an Instructor classifier); or
- folds it into a single rolling `history.summary` via one cheap LLM call
  (`COMPRESSION_MODEL`), which keeps the previous summary if the call fails.

The composed context the model sees is `[summary?] + anchors + recent window`, and the
system prompt is still regenerated every turn on top. Trimming now belongs to the
policy, not to `append`.

**Runtime audience tiers** (`app/sessions/tier_resolver.py`). The tier
(`executive | pm | developer | default`) is resolved from the transcript and metadata
by a precedence-ordered rule chain — an explicit `tier` form field always wins, then
NDA/regulatory → executive, two-plus infra keywords → developer, a ≤2-person team →
pm, else default — and the rule name is returned so `GET /sessions/{id}` can show
*why*. Prompt **v3** turns the tier into an `<audience>` block (executive = risk-first
and jargon-free; pm = milestones; developer = technical) and adds an explicit
`<output_schema>` contract.

**Actor-Critic-Boss** (`app/services/{critic,boss}.py`). `POST …/estimate-acb` runs the
conversational pipeline through an audit loop: the **actor** drafts an estimation, an
independent **critic** returns structured `CriticFeedback` (`accept | needs_iteration |
reject` plus typed issues), and the **boss** decides — accept, iterate (re-render the
prompt with `<critic_feedback>` and re-draft, up to `BOSS_MAX_ITERATIONS`), or
synthesize. The synthesize path keeps the last draft and prepends the open caveats with
a floored confidence rather than blanking the answer. The session records only the
final result, and the response carries the `acb` trail for the UI.

## Evals and stress

Two CLIs measure the system without adding to the pytest suite.

```shell
uv run python -m evals.run --mode actor        # golden set; --mode acb for the Boss loop
uv run python -m evals.stress.fixtures.build_pdfs   # once — builds the 5/20/50/100 KB PDFs
uv run python -m evals.stress.run --http http://localhost:8000
```

`evals/` holds 16 `GoldenCase`s (`golden_dataset.json`) and three deterministic metrics
— schema adherence, cost/duration bounds and content recall. `evals/run.py` fires each
case at `/sessions/{id}/estimate` or `/sessions/{id}/estimate-acb` (in-process by
default, `--http` for a live service), prints a per-case table and exits non-zero on
any failing case. `evals/stress/` walks three ≥20-turn scenarios (`growing`, `pivot`,
`contradiction`) across attachment sizes and repeats, writing a 22-column
`results.csv` (gitignored) plus the population of `evals/stress/REPORT.md`. Both are
hermetic in tests via `tests/test_evals_*.py` and `tests/test_stress_*.py`.

## Prompts

Templates live at `app/prompts/<use_case>/<version>/<role>.j2` and are rendered by
`app/prompts/loader.py` with Jinja2 (`StrictUndefined`, so a typo in a variable fails
loudly at render time instead of shipping an empty instruction).

- `system.j2` — the estimator's role, its scope (currency, rates, phase breakdown),
  and the branches for `output_format` and `detail_level`.
- `user.j2` — the project description inside a delimited block, plus the project type.
- `examples.j2` — calibration examples, included by `system.j2` so they can be swapped
  without touching the instructions around them.

The version is a string at the call site (`PROMPT_VERSION = "v1"` in
`app/routers/estimations.py`) and is echoed back in the response. Adding `v2/` beside
`v1/` is the whole upgrade: no code change, and a different cache key, because the
cache hashes the rendered prompt text. The older transcription flow still assembles its
prompt in Python (`app/services/llm_service.py`, from `app/context/examples.py`).

The conversational flow renders `estimation/v2/` (the v1 instructions plus a
`<project_metadata>` block that is empty on the first turn and carries the facts
agreed so far afterwards). `metadata_extraction/v1/` is the LLM fallback, used only
when the heuristic extractor finds nothing structured for a turn.

## Configuration

Settings are read from `.env` via `app/config.py`:

- `PRIMARY_MODEL` / `FALLBACK_MODEL` — LiteLLM model strings. The primary is
  `deepseek/deepseek-flash`; the fallback is `gpt-4o-mini`
  (`DEFAULT_FALLBACK_MODEL`, which the Streamlit sidebars also display) and takes
  over when the primary fails, so it needs `OPENAI_API_KEY`.
- `MAX_OUTPUT_TOKENS` — the single default for the output cap. A request may
  override it with `max_tokens`; omitting it uses this value.
- `ENABLE_THINKING` — **off by default**. DeepSeek thinks by default and bills its
  chain of thought as output tokens. Measured on the same transcription: thinking on
  billed 4363 output tokens for 1812 characters of answer at $0.0029 and 26.5s;
  thinking off billed 646 tokens for 646 streamed characters at $0.0007 and 12.2s.
  Set `ENABLE_THINKING=true` to get the reasoning back. The switch is only sent to
  DeepSeek — Anthropic's extended thinking is opt-in, so there is nothing to disable
  on the fallback path. The structured (Instructor) calls send the same switch:
  with thinking on, DeepSeek rejects Instructor's `tool_choice` ("Thinking mode does
  not support this tool_choice"), so structured output requires it off.
- `DEEPSEEK_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` — for `deepseek`, the
  key may live in either the DeepSeek or the legacy OpenAI slot. Model overrides use
  their own provider's key: the `gpt-4o-mini` metadata extractor sends
  `OPENAI_API_KEY`, never the DeepSeek one.
- `REDIS_URL` / `CACHE_TTL` — exact-match response cache. If Redis is unreachable
  the service logs a warning and continues uncached, so estimates still work.
- `MAX_ATTACHMENT_CHARS` — per-attachment cap on extracted text (default 60000).
- `MAX_CONVERSATION_TURNS` — the session history window, counted in user/assistant
  pairs (default 6).
- `METADATA_LLM_FALLBACK` — whether the LLM metadata extractor runs when the
  heuristic finds no project name, team size or technology for a turn (default `true`).
- `METADATA_EXTRACTOR_MODEL` — the small model used by that fallback.
- `ANCHOR_DETECTION_MODE` — `heuristic` (regex, no LLM call, default) or `llm`
  (Instructor binary classifier) for the compression anchor detector.
- `COMPRESSION_MODEL` — the cheap model that folds evicted turns into the rolling
  summary.
- `CONVERSATIONAL_PROMPT_VERSION` — the conversational template version (default `v3`;
  `v2` is the Session-5 baseline without the audience block).
- `CRITIC_MODEL` — the auditor model for the Actor-Critic-Boss loop.
- `BOSS_MAX_ITERATIONS` — max actor+critic rounds before the Boss synthesizes.
- `EMBEDDING_MODEL` / `SEMANTIC_CACHE_THRESHOLD` / `SEMANTIC_CACHE_TTL` /
  `SEMANTIC_CACHE_LOG_ONLY` — the semantic cache. It needs `OPENAI_API_KEY` for
  embeddings **and** a Redis with RediSearch (compose ships `redis/redis-stack`, which
  has it; a vanilla `redis:7-alpine` would not). The RediSearch check runs before the
  embedding client is built, so a Redis without it disables the cache immediately
  instead of stalling the first request on an OpenAI round-trip.
- `LLM_TIMEOUT` / `LLM_RETRIES`.
- `AGENT_MODEL` / `AGENT_REASONING_EFFORT` / `AGENT_MAX_ITERATIONS` /
  `AGENT_SEARCH_TOP_K` / `AGENT_SEARCH_DISTANCE_THRESHOLD` — Session 12's agent. The
  model drives the raw Responses API, so it needs `OPENAI_API_KEY`.
- `TASK_HOURS_TOP_K` / `TASK_HOURS_DISTANCE_THRESHOLD` /
  `TASK_HOURS_CONTRADICTION_THRESHOLD` / `TASK_HOURS_LOW_RELIABILITY` — Session 13's
  per-task consensus: how many neighbours, how close they must be, when they count as
  contradicting, and how low reliability has to fall before the agent re-searches.
- `GRAPH_EXTRACTION_MODEL` / `GRAPH_GENERATION_MODEL` / `LOGFIRE_SERVICE_NAME` —
  Session 13's graph. Both model ids are in `MODEL_COSTS`. Logfire exports only when
  `LOGFIRE_TOKEN` is set; without it the spans still run locally and the exported
  `trace.jsonl` still carries the run.
- `GRAPH_CLASSIFIER_MODEL` / `GRAPH_ANALYSIS_MODEL` / `GRAPH_PROPOSAL_MODEL` /
  `GRAPH_PROPOSAL_ENABLED` / `GRAPH_PERSONAS_ENABLED` /
  `GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY` — Session 13 live: one model per agent, the
  bonus proposal opt-out, the persona toggle, and the complexity→effort map (a JSON
  object, e.g. `{"high":"high"}`).

Prices per model live in `MODEL_COSTS` in `app/services/llm_wrapper.py`. A model
missing from that table is reported as `$0.000000` and logged as
`model_not_in_cost_table`.

## Cache, cost and the running total

The exact-match Redis cache stores responses under `estimation:v2:<sha256>` keys, the
hash covering the system prompt, the user message and the generation knobs. Any change
to a template, the model or `max_tokens` therefore invalidates its entries implicitly —
there is nothing to flush by hand.

A replay is never billed, and the two flows report that differently **on purpose**:

- `/new-estimate` returns the **cached token counts** with `cost_usd: 0` and
  `cache_hit: true`. An identical prompt tokenises identically, so the counts are a
  property of the answer you are looking at; only the cost belongs to the call. The
  loader sidebar labels it `Cache hit, $0 USD` and still shows the counts.
- `/estimate/stream` reports **all zeros**, tokens included, because that client scores
  a run by what it cost, where zeros are the useful reading.

`GET /api/v1/usage` sums every `/new-estimate` call the process has served, charging
cache hits nothing. Those totals live in the API process's memory
(`app/services/usage_ledger.py`), which is deliberate: they survive a browser refresh
or a new Streamlit session, but **not** an API restart — and in development, where
uvicorn runs with `--reload`, not a code save either. Editing a file resets the total
while the Redis cache keeps its entries. Move the ledger into Redis if the total has to
outlive the process.

## Running Redis locally

Redis is optional — with it unreachable the service logs a warning and keeps estimating
uncached. `docker compose up -d redis` is the simplest way to get one on `localhost:6379`
for local (non-compose) development; without compose, run it directly:

```shell
docker run -d --name estimator-redis -p 6379:6379 redis:7-alpine
docker exec estimator-redis redis-cli ping      # PONG
```

Then send the same transcription twice. Verified behaviour on this machine:

- cold request: 3.7s, one SSE frame per token, `usage` carrying real tokens and cost,
  logs showing `cache_miss` … `cache_stored` under `estimation:v2:…`
- replay of the same body: 0.2s, a single `token` frame, `usage` all zeros, logs
  showing `cache_hit`

`docker rm -f estimator-redis` stops and removes it. `REDIS_URL` points the app
elsewhere and `CACHE_TTL` controls how long entries live.

## Running the tests

```shell
uv run pytest                                    # whole suite
uv run pytest tests/test_estimation_v1.py -v     # typed flow: route contract + prompt wiring
uv run pytest tests/test_sessions_api.py -v      # conversational endpoints (sync integration)
uv run pytest tests/test_sessions_integration.py -v  # async scenarios: metadata, PDF, window, weird, perf
uv run pytest tests/test_estimations_api.py -v   # one file
uv run pytest tests/test_llm_service.py -v
uv run pytest "tests/test_estimations_api.py::test_stream_reports_usage_and_cost_after_the_tokens" -v
```

Measured today: **1722 passed, 25 skipped** — the skips are the opt-in Postgres
tests (set `TEST_DATABASE_URL` to run them; they need a live database).

The suite is hermetic: settings are built in-process (`_env_file=None`), both provider
paths are stubbed — a recorder for `/estimate`, an injected fake wrapper for the
streaming and typed flows — and the usage ledger is replaced per test, so no test reads
your `.env`, calls the network, or accumulates into the process-wide totals. The
session tests replace the store and the estimation service through
`app.dependency_overrides`, so no provider or Redis is reached either.

## Specs

`specs/` holds one numbered document per change: the problem, the decision, the API
contract, and the evidence that it works. It is the place to look for *why* something
is the way it is; `specs/README.md` explains the convention and indexes them.
