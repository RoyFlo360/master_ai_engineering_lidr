# Session 13 plan — synthesis substrate, `session_12_live` parity, then the LangGraph graph, the exported run artifacts and the UI tab

- **Status:** **DRAFT — waiting for your approval. No code has been written.** Six
  decisions are settled (§5: D1, D3, D5, D7, D8, D9); the rest carry a
  recommendation and can be overridden in one line.
- **Sources:** `docs/instrucctions-missing/instructions_session13.md` (the brief,
  8.6 KB, now complete) and `docs/instrucctions-missing/MISSING-session13.md`
  (the gap analysis, 59 KB, §0–§16).
- **Baseline (measured 2026-11-29):** branch `session-13-2026-09`, HEAD `8f10235`
  "Add session_12 files" (2026-11-22), tree clean.
  `uv run pytest -q` → **1210 passed, 24 skipped, 3 warnings in 102.02s**
  (the 24 skips are the three `postgres`-marked files, gated on
  `TEST_DATABASE_URL`). `uv run pytest -q tests/test_docs_links.py` → 21 passed.
- **Reference freezes:** three, because this plan does three things.
  - `origin/session_11_live` @ `9f41307` — the synthesis substrate Track A ports
    (`quality/synthesis.py`, `task_hours.py`, the task corpus).
  - `origin/session_12_live` @ `4489a73` "session 12 completed" (2026-07-10),
    18 files, +1793/−462 — Track B.
  - `origin/session_13` @ `4c23c2e` "solved pre exercise session 13" (2026-07-11),
    23 files, +1636/−68 — Track C.
  - `origin/session_13_live` @ `c20b171` is **out of scope** (§13) and is used only
    to price the next session.
  - `estimator-web/` excluded from every git command and every conclusion.

---

## 1. What the brief settles, and what it leaves open

The brief is now complete, so most of the gap analysis's open questions are
answered. This is the mapping; everything not on the "answered" side becomes a
question in §5.

### 1.1 Answered by the brief

| Gap-analysis item | Brief text | Resolution |
| --- | --- | --- |
| Dependencies | `uv add langgraph langgraph-checkpoint-postgres logfire` | Track C adds all three, pinned in `pyproject.toml` (§3.3) |
| D1 order | "Build upon your existing AI service (S9–S12)" | Your instruction: Track A → Track B → Track C, in that order |
| Graph shape | five nodes, sequentially wired | `START → extract_requirements → classify_components → search_budgets → generate_estimate → validate_and_consolidate → END` |
| State | "typed state (`TypedDict`) … at least one accumulator reducer" | two reducers minimum; this plan adds a third (`events`) so the trace is exportable without Logfire (§5, D12) |
| Persistence | "checkpointer using the project's Postgres … `thread_id` for each execution" | `AsyncPostgresSaver` over `DATABASE_URL`, `thread_id = estimation_id` |
| Observability | "Instrument the workflow using Logfire … dedicated span for each node" | Logfire, plus exported artifacts (§10) |
| Conditional edge | "if validation fails, route to an end state with `status = "needs_review"`" | `route_on_status` conditional edge, both arms to `END` |
| Out of scope | Send API, retries/backoff/timeouts/circuit breakers, `interrupt()`, trace-driven optimisation | §13, non-goals |
| Done criteria | five bullets (graph runs, typed state, pure nodes, checkpointer, trace per node) | §9 maps each to a test and an artifact |

### 1.2 Not addressed — still ours to decide

| # | Question | Why the brief cannot settle it |
| --- | --- | --- |
| P1 | The substrate the graph's `search_budgets` searches | The brief says "reuse your S9–S12 retrieval". Ours is budget-component only; there is no `historical_task` corpus, no `task_hours`, no synthesis (§2) |
| P2 | `session_12_live` scope and its wizard contracts | The brief starts from "your S12 agent"; ours is the pre-work single-shot loop, and the live branch's two-phase agent is what the graph's retrieval adapter comes from |
| P3 | Hours vs engineer-days | The brief never names a unit; the reference uses days, the product uses hours |
| P4 | Graph model ids | The brief names no model; the reference defaults to `gpt-4o-mini`/`gpt-4o` |
| P5 | What "complete trace" must produce as a file | The brief says Logfire; your instruction adds `logs.txt` and the graphs in `exercises/session_13/` |
| P6 | Checkpointer on SQLite (laptop/test) | The brief assumes Postgres; our default `DATABASE_URL` is SQLite (gotcha 43) |
| P7 | Where the Streamlit tab lives and what it may write | Unmentioned in the brief; your instruction adds the tab and the export |
| P8 | Endpoint path and response shape | The brief says "the contract remains unchanged"; ours has no graph endpoint yet |
| P9 | Spend reporting for the graph's three LLM nodes | Unmentioned; they go through `LLMWrapper`, so cost comes from `MODEL_COSTS` |
| P10 | Prompt home | Brief shows no prompts; our prompt law forbids Python-built prompt text |

---

## 2. What the brief asks for, in this repo's terms

| Brief item | What it becomes here |
| --- | --- |
| `graph/state.py` | `app/domain/graph/state.py` — `Component`, `BudgetMatch`, `EstimationState` (`total=False`), three `operator.add` reducers |
| `graph/nodes.py` | `app/domain/graph/nodes.py` — five async `state -> partial update` functions, each inside `logfire.span("node: …")` |
| `graph/build.py` | `app/domain/graph/build.py` — `build_graph(checkpointer=None)` + `route_on_status` |
| Checkpointer | `app/domain/graph/checkpointer.py` — `saver_conninfo`, `open_checkpointer()` |
| Logfire | `app/domain/graph/observability.py` — `configure_logfire(app)` |
| Endpoint | `app/domain/schemas/graph_estimation.py` + `app/routers/estimate_graph.py` — `POST /v1/estimate/graph` |
| "Reuse your S9–S12 retrieval" | `app/generation/rag/agent_retrieval.py::make_retrieval_backend` (Track B) over `retrieve()` (existing) |
| Structured LLM nodes | `LLMWrapper.complete_structured` (`app/services/llm_wrapper.py:265-291`) with `GRAPH_*` models |
| "Complete trace" | Logfire spans **and** an exported bundle per run (§10) |
| Done-criteria artifacts | `exercises/session_13/` — `logs.txt`, `run_report.md`, `trace.jsonl`, `graph.mmd`, `graph.dot`, `run_state.json` |
| UI | fifth Streamlit tab, `streamlit_graph_tab.py`, mounted by `streamlit_app_loader.py` |

---

## 3. Conflicts and discrepancies found while reading the brief against the repo

### 3.1 "Reuse your S9–S12 retrieval" — the corpus it assumes does not exist here

The brief's `search_budgets` is expected to find historical engineer-hours per
component. Ours retrieves `budget_component` chunks only:

- `app/embedding_pipeline/store/repository.py:29` — `BUDGET_COMPONENT =
  "budget_component"`, written at `:101`.
- `ChunkStore.search` filters on distance only (`:110-155`); there is no
  `chunk_type` predicate.
- No `app/generation/rag/task_hours.py`, no `data/task_corpus.json`,
  no `quality/synthesis.py` (`app/generation/rag/quality/` holds only
  `augmentation.py` and `hallucination.py`).
- `SYNTHESIS_ENABLED` is declared and inert (`app/config.py:149`; gotcha 89).

This is **Track A**, and it is not optional: without it the graph grounds on
budget components, not task hours, and `session_12_live`'s `/hours` cannot exist.

### 3.2 The live branch's retrieval adapter is missing, and so is a field it needs

- `app/generation/rag/agent_retrieval.py` does not exist; `session_12_live` adds
  the 75-line `make_retrieval_backend` the graph imports.
- Our agent item dict has **no `distance`** (`app/generation/agentic/agent_tools.py:225-234`,
  `_item_of`), and the reference's `derive_task_hours` needs a distance to weight
  the consensus. `RetrievedChunk.distance` is `None` for lexical-only hits
  (gotcha 75), so the coercion must be decided and documented (D13).

### 3.3 `langgraph` is only a transitive dependency

`uv.lock:1443-1457` pins `langgraph 1.2.22` **because `langchain` depends on it**
(`uv.lock:1315-1323`). `langgraph-checkpoint-postgres` and `logfire` are absent
(`importlib.util.find_spec` → `None`, verified 2026-11-29). Depending on a
transitive package is not a declaration; Track C adds all three explicitly and
reads the lock diff (`uv lock --check` is the gate, not `uv sync`).

### 3.4 The brief's sync-looking node signature vs our async stack

The brief shows `def search_budgets(state)` and `await graph.ainvoke(...)`. The
reference uses `async def` nodes, and our retrieval, wrapper and checkpointer are
all async. Plan: `async def` nodes; `graph.ainvoke` in the route and the CLI.

### 3.5 `logfire.instrument_asyncpg()` is in the brief's snippet, not in the reference

The reference instruments FastAPI and httpx only. `logfire[fastapi,httpx]` may not
ship the asyncpg instrumentation. Plan: instrument FastAPI and httpx; attempt
`instrument_asyncpg` inside the same try/except and log when it is unavailable.
Our graph's own DB use is the psycopg3 checkpointer, not asyncpg.

### 3.6 Engineer-days vs hours

The reference's `ConsolidatedEstimate` is engineer-days with `HOURS_PER_DAY = 8`.
Our product unit is hours (`GroundedEstimate.total_hours`,
`AgentEstimate.total_hours`). **Decision D9: hours.** No conversion constant, no
second unit in the codebase. This changes the node prompts and the validator
ranges; it is recorded as a deliberate difference (§8 #2).

### 3.7 Postgres-only checkpointer vs a SQLite default

`DATABASE_URL` defaults to `sqlite:///…/var/estimator.db` (`app/config.py`, the
ingestion block; gotcha 43). `AsyncPostgresSaver` cannot use it. **Decision D6
(recommendation, not asked):** in the app, try the Postgres saver; on failure log
`graph_checkpointer_unavailable` and fall back to `MemorySaver`, and expose
`checkpointer: "postgres" | "memory"` in the response so non-resumability is
visible, never silent. Tests always use `MemorySaver`.

### 3.8 `session_13_live`'s `task_hours` import chain

`session_13_live`'s `run_task_hours_recovery_agent` and its `estimate_task_hours`
node both come from `session_12_live`; `session_12_live` needs `task_hours`; and
`task_hours` imports `quality/synthesis.py`. That chain is why the order is
A → B → C and not a choice of emphasis.

### 3.9 `sample_transcript_complex.txt` already exists here

`exercises/session-12/sample_transcript_complex.txt` (49 lines) is the transcript
the Session-12 kit shipped. The brief asks for a run over
`sample_transcript_complex.txt`; Track D copies it into `exercises/session_13/`
so the new kit is self-contained, and the copy is recorded as a copy (not a new
fixture, not reference output).

### 3.10 No `pytest-asyncio` in this repo

The reference's graph tests use `@pytest.mark.asyncio`; we have **no**
`pytest-asyncio` dependency (`uv.lock` has none; `pyproject.toml:66-70` lists
`httpx`, `mutmut`, `pytest` only). Our async tests call `asyncio.run(...)`
(`tests/test_agent_loop.py:97`, `:244`). The graph tests follow that pattern; do
not port the marker.

---

## 4. What this plan builds

### 4.1 Track A — the synthesis substrate (the pending item, gotcha 89)

| # | Artefact | Our adaptation | Depends on |
| --- | --- | --- | --- |
| A-A | `data/task_corpus.json` + `scripts/build_task_corpus.py` | deterministic, seeded generator over our `BudgetComponent` schema; no copy of the reference's 20,095-line output | nothing |
| A-B | `historical_task` chunk type + `ChunkStore.search(chunk_types=…)` | one table, a new constant and a predicate; the structural chunker's template is frozen (`structural.py:37`) | A-A |
| A-C | `app/generation/rag/task_hours.py` | `compose_task_search_text`, `distance_weighted_consensus`, `estimate_one`, `estimate_all` | A-B |
| A-D | `app/generation/rag/quality/synthesis.py` | `HourRange` + `synthesize_range` on the coefficient of variation; `SYNTHESIS_ENABLED` gains its consumer | A-C |

### 4.2 Track B — `session_12_live` parity (full wizard, D3 = a)

| # | Artefact | Our adaptation |
| --- | --- | --- |
| B-A | `GenerateResult`, `TaskHoursResult`, `WorkModule`, `TaskItem`, `TaskNeighbor`, `TaskHoursEstimate`, `TaskHoursModuleInput` | added to `app/generation/rag/schemas.py`; hours, not days; new models, never a relaxation of `GroundedEstimate` |
| B-B | `app/generation/rag/prompt_builder.py` + J2 templates | `app/prompts/rag_structure/v1/` and the existing `rag_grounded_estimation/v1/` stay separate; no Python prompt text |
| B-C | `POST /v1/estimate/stages/structure`, `POST /v1/estimate/tasks/hours` | the deterministic wizard the agent compares against |
| B-D | `app/generation/rag/agent_retrieval.py` | `make_retrieval_backend(top_k=None, distance_threshold=None)` over our `retrieve()`; `distance` included (D13) |
| B-E | `run_structure_agent`, `run_task_hours_recovery_agent`, `derive_task_hours` | `app/generation/agentic/`; J2 prompts under `app/prompts/agentic_structure/v1/` and `app/prompts/agentic_hours_recovery/v1/` |
| B-F | `app/domain/agent_estimation.py` (conductor) | `agent_propose_structure`, `agent_estimate_task_hours`; the merge keeps grounded rows |
| B-G | `app/domain/schemas/agent_trace.py` | `AgentStep`/`AgentTrace` move to a shared contract layer so `rag` schemas can carry them without importing `agentic` |
| B-H | `POST /v1/estimate/agent/structure`, `POST /v1/estimate/agent/hours` | thin routes; 422 / 503 / 502, no auth (deliberate, §8 #3) |

### 4.3 Track C — the LangGraph pre-work

```
app/domain/graph/
  __init__.py        build_graph, EstimationState, Component, BudgetMatch
  state.py           TypedDicts + three reducers (budget_matches, errors, events)
  schemas.py         RequirementsExtraction, ComponentClassification, ConsolidatedEstimate (hours)
  nodes.py           five async nodes, logfire spans, soft-fail per component
  build.py           build_graph(checkpointer=None) + route_on_status
  checkpointer.py    saver_conninfo + open_checkpointer (Postgres, MemorySaver fallback)
  observability.py   configure_logfire(app)
  artifacts.py       pure builders: mermaid, dot, trace records, markdown report, bundle writer
app/domain/schemas/graph_estimation.py   request/response contract (hours)
app/routers/estimate_graph.py            POST /v1/estimate/graph
scripts/run_graph_s13.py                 CLI: --memory --stub --out --json --no-export
```

### 4.4 Track D — exported run artifacts and the Streamlit tab

- `streamlit_graph_tab.py` — pure helpers (`build_graph_payload`, `summarise_run`,
  `node_rows`, `trace_rows`, `mermaid_of`, `dot_of`) plus
  `render_graph_tab(*, base_url, client=None, poster=None)`, following
  `streamlit_rag_tab.py`'s shape (widget calls inside the render function).
- Fifth tab in `streamlit_app_loader.py:166` — body mirrors `:355-357` / `:364-366`
  (a local import inside the tab, never at module scope).
- `exercises/session_13/` — the kit and the recorded run (§10).
- `tests/test_streamlit_graph_tab.py`, `tests/test_graph_artifacts.py`.

---

## 5. Decisions

### 5.1 Settled by your answers (2026-11-29)

| # | Decision | Answer |
| --- | --- | --- |
| D1 | Order and scope | **A → B → C, full**: synthesis substrate, then `session_12_live`, then the graph. |
| D3 | Wizard contract | **Full wizard**: `GenerateResult`/`TaskHoursResult` + `/stages/structure` + `/tasks/hours` + `prompt_builder`, so the agent has the deterministic comparison path. |
| D5 | Graph tab | **Trigger + render + export**: the tab posts `/v1/estimate/graph`, renders the state/trace/graphs, and writes the run bundle to `exercises/session_13/` after each run. |
| D7 | Graph models | **`GRAPH_EXTRACTION_MODEL = "gpt-4o-mini"`, `GRAPH_GENERATION_MODEL = "gpt-4o"`**; both are in `MODEL_COSTS` (`llm_wrapper.py:39-51`: 0.15/0.60 and 2.50/10.00). Configurable, never hard-coded in a node. |
| D8 | Trace tool | **Logfire + exported artifacts**: `logfire[fastapi,httpx]`; no `LOGFIRE_TOKEN` means spans run locally only; every run also writes the §10 bundle. |
| D9 | Estimate unit | **Hours.** `ConsolidatedEstimate.total_hours` and per-component `estimated_hours`; validator ranges in hours. |

### 5.2 Recommendations still open (one line each to accept or override)

| # | Decision | Options | Recommendation | Impact if deferred |
| --- | --- | --- | --- | --- |
| D2 | Synthesis depth | (a) full port (generator + corpus + `task_hours` + `synthesis`) · (b) `task_hours` over existing chunks | **(a)** — gotcha 89 says do not half-port | (b) leaves nothing `historical_task` to search |
| D4 | Graph package home | (a) `app/domain/graph/` · (b) `app/generation/graph/` | **(a)** — the graph is a conductor like the reference's, and `app/domain/` is introduced once for both the conductor (B-F) and the graph | A later move touches every import and both boundary docs |
| D6 | Checkpointer fallback | (a) Postgres only, 503 · (b) MemorySaver fallback, labelled in the response | **(b)** — a laptop run must not 503, and `checkpointer` in the response keeps it honest | (a) breaks local dev; (b) without the label hides non-resumability |
| D10 | `distance` for `derive_task_hours` | (a) `RetrievedChunk.distance or 1.0` inside the adapter only · (b) reject lexical-only neighbours · (c) run the backend vector-only | **(a)**, documented, never written back into `RetrievedChunk` | (b) discards usable hits; (c) loses hybrid recall |
| D11 | Extra state field for the trace | (a) add `events: Annotated[list[NodeEvent], operator.add]` · (b) derive the trace from Logfire only | **(a)** — the exported trace works without a Logfire token and is testable hermetically | (b) makes the deliverable depend on a paid token |
| D12 | Endpoint contract | (a) `POST /v1/estimate/graph` → `{estimation_id, checkpointer, status, estimate, requirements, components, budget_matches, errors, node_events, graph_mermaid, duration_ms}` · (b) mirror the reference's seven fields only | **(a)** — the UI and the artifact writer both need the trace; extras are additive | (b) forces the tab to re-derive the trace it cannot see |
| D13 | Export trigger | (a) CLI and Streamlit tab both write the bundle; the API stays side-effect free · (b) the API writes it | **(a)** — routers must not do file I/O (`rules/development.md`) | (b) couples an HTTP call to the filesystem |
| D14 | Spec numbering | (a) one spec 024 · (b) split 024 (synthesis) / 025 (S12-live) / 026 (graph) / 027 (UI+artifacts) | **(b)** — each track lands independently and has its own Verification section | (a) becomes a 40-page spec whose status cannot be honest piecewise |

---

## 6. Phases

Each phase ends with `uv run pytest -q` green (unless it says otherwise) and
`uv run pytest -q tests/test_docs_links.py` green. TDD ordering is §7: the red
tests for a phase are written first.

### Group A — synthesis substrate

**A0 — Specs, decisions, corpus contract (0.5 day).**

- Specs `024`–`027` (D14), each with a Verification section; update
  `specs/README.md`. A new top-level package (`app/domain/`) needs its spec first
  (`rules/development.md`).
- **Verify:** `uv run pytest -q tests/test_docs_links.py`.

**A1 — Task corpus and chunk type (1.5 days).**

- `scripts/build_task_corpus.py`: seeded, deterministic generation of modules →
  tasks with hours, emitted as our `BudgetComponent` (`app/embedding_pipeline/schemas.py`);
  `--generate-only` writes `data/task_corpus.json`, `--ingest` posts through the
  real ingest path.
- `historical_task` chunk type constant beside `BUDGET_COMPONENT`
  (`app/embedding_pipeline/store/repository.py:29`); `ChunkStore.search(chunk_types=…)`
  as an optional predicate (default `None` = today's behaviour).
- **Verify:** `uv run pytest -q tests/test_task_corpus.py tests/test_retrieval_chunk_type.py`.

**A2 — `task_hours` (1.5 days).**

- `compose_task_search_text`, `distance_weighted_consensus` (inverse-distance
  weighted mean, reliability = similarity × agreement, dispersion = CV),
  `estimate_one`, `estimate_all`; no-match returns `has_match=False`, never `0`.
- **Verify:** `uv run pytest -q tests/test_task_hours.py`.

**A3 — Contradiction synthesis (1 day).**

- `quality/synthesis.py`: `HourRange`, `synthesize_range` on the dispersion;
  `task_hours` consumes it only when `SYNTHESIS_ENABLED` resolves true.
- **Verify:** `uv run pytest -q tests/test_synthesis.py tests/test_runtime_config.py`.

**A4 — Docs and closeout for Group A (0.5 day).**

- AGENTS.md gotcha 89 rewritten from "not built" to "built, here"; `docs/data-flows.md`
  gains the task-hours flow; spec 024 → Implemented with evidence.
- **Verify:** `uv run pytest -q tests/test_docs_links.py`.

### Group B — `session_12_live` parity (full wizard)

**B0 — Wizard contracts and prompts (1 day).**

- `GenerateResult`, `TaskHoursResult`, `WorkModule`, `TaskItem`,
  `TaskHoursModuleInput`, `TaskHoursEstimate`, `TaskNeighbor` in
  `app/generation/rag/schemas.py`; `app/generation/rag/prompt_builder.py` +
  `app/prompts/rag_structure/v1/*.j2`.
- **Verify:** `uv run pytest -q tests/test_rag_wizard_schemas.py`.

**B1 — Deterministic wizard routes (1 day).**

- `POST /v1/estimate/stages/structure` and `POST /v1/estimate/tasks/hours`,
  `response_model` declared, 422/502 mapping like the sibling stage routes
  (`app/generation/rag/estimate_router.py:242-418`).
- **Verify:** `uv run pytest -q tests/test_estimate_wizard_routes.py`.

**B2 — Agent trace contract move + tools (1 day).**

- `app/domain/schemas/agent_trace.py` (AgentStep/AgentTrace), `rag` schemas import
  it; `derive_task_hours` tool + `DeriveTaskHoursNeighbor/Args`;
  `AgentStructure/AgentTaskRef/AgentTaskDerivation/AgentTaskHoursRun`.
- **Verify:** `uv run pytest -q tests/test_agent_schemas.py tests/test_agent_tools.py`.

**B3 — Retrieval backend factory (0.5 day).**

- `app/generation/rag/agent_retrieval.py`: `make_retrieval_backend(top_k,
  distance_threshold)` → async `(query, sectors) -> list[dict]`, with
  `distance` and `estimated_hours` (D10), `CONTENT_PREVIEW_CHARS = 160`.
- **Verify:** `uv run pytest -q tests/test_agent_retrieval_backend.py`.

**B4 — The two agent phases (1.5 days).**

- `run_structure_agent`, `run_task_hours_recovery_agent`; J2 prompts; reuse the
  loop mechanics already pinned by `tests/test_agent_internals.py`.
- **Verify:** `uv run pytest -q tests/test_agent_live_phases.py`.

**B5 — Conductor and routes (1 day).**

- `app/domain/agent_estimation.py`: structure mapping (no hours, `grounded=False`),
  flagged-task selection (no match / contradiction / low reliability), merge that
  never overwrites a grounded row; `POST /v1/estimate/agent/{structure,hours}`.
- **Verify:** `uv run pytest -q tests/test_agent_conductor.py tests/test_estimate_agent_live_routes.py`.

### Group C — the LangGraph graph

**C0 — Dependencies (0.25 day).**

- `uv add langgraph langgraph-checkpoint-postgres "logfire[fastapi,httpx]"`;
  read the lock diff; `docker compose build` and restart.
- **Verify:** `uv lock --check`; `uv run python -c "import langgraph,
  langgraph.checkpoint.postgres, logfire; print('ok')"`.

**C1 — State and node schemas (0.75 day).**

- `state.py` (three reducers, `total=False`), `schemas.py`
  (`RequirementsExtraction`, `ComponentClassification`, `ConsolidatedEstimate`
  in hours).
- **Verify:** `uv run pytest -q tests/test_graph_state.py`.

**C2 — The five nodes (1.5 days).**

- `nodes.py`: requirements → components → per-component sequential search →
  hours estimate → validation/status; per-component soft-fail into `errors`;
  every node inside `logfire.span`; every node appends a `NodeEvent`.
- **Verify:** `uv run pytest -q tests/test_graph_nodes.py`.

**C3 — Build and conditional exit (0.5 day).**

- `build.py`, `route_on_status`; `checkpointer=None` still compiles.
- **Verify:** `uv run pytest -q tests/test_graph_build.py`.

**C4 — Checkpointer and observability (1 day).**

- `saver_conninfo` (strip `+psycopg`/`+asyncpg`), `open_checkpointer()` with
  idempotent `setup()`, MemorySaver fallback (D6); `configure_logfire(app)`
  never raising.
- **Verify:** `uv run pytest -q tests/test_graph_checkpointer.py tests/test_graph_observability.py`;
  one `postgres`-marked test creating the three checkpoint tables.

**C5 — Router, lifespan, artifacts writer (1 day).**

- `app/domain/schemas/graph_estimation.py`, `app/routers/estimate_graph.py`,
  lifespan wiring with `AsyncExitStack` (local imports, `app.state.graph = None`
  on failure → 503), and `artifacts.py`.
- **Verify:** `uv run pytest -q tests/test_estimate_graph_route.py tests/test_graph_artifacts.py`.

**C6 — CLI (0.5 day).**

- `scripts/run_graph_s13.py`: `--transcript`, `--estimation-id`, `--memory`,
  `--stub`, `--out`, `--no-export`, `--json`; prints the report and writes the
  bundle unless `--no-export`.
- **Verify:** `uv run python scripts/run_graph_s13.py --help`; a `--memory --stub`
  run.

### Group D — UI tab, recorded run, report

**D1 — Streamlit tab (1 day).**

- `streamlit_graph_tab.py` (pure helpers + render), fifth tab in
  `streamlit_app_loader.py:166`; renders estimate, components, budget matches,
  node events, the Mermaid graph, `checkpointer`, `status`, and the export path.
- **Verify:** `uv run pytest -q tests/test_streamlit_graph_tab.py`;
  `uv run python -m py_compile streamlit_graph_tab.py streamlit_app_loader.py`.

**D2 — Kit and artifact export (0.5 day).**

- `exercises/session_13/` with `README.md`, `sample_transcript_complex.txt`
  (copied), and the run bundle layout of §10; `write_run_bundle` used by the CLI
  and the tab.
- **Verify:** `uv run pytest -q tests/test_graph_artifacts.py` plus a local run
  that produces every file.

**D3 — The recorded run and the report (0.5 day + billed).**

- One authorized run over `exercises/session_13/sample_transcript_complex.txt`
  against the compose stack with the corpus ingested; commit the bundle and
  `session13_report.md`.
- **Verify:** §9's checklist and the run commands in §9.

**Estimate:** A 4–5 days · B 6–7 days (full wizard) · C 5.5–6.5 days ·
D 2–3 days + two billed operations (corpus embeddings, graph run).
**Total ≈ 18–21 working days.** Track C alone is ~7 days if you later want to
re-cut the plan.

---

## 7. TDD protocol and the test strategy (the rules, applied)

The operating model is Session 11's and 12's: architect holds the contract, QA
writes the red suite, backend makes it green, ownership is disjoint. The
categories below are `rules/testing.md`'s four (**Unit, Integration, Performance,
Security**) plus the three Session-12 additions the repo now treats as required
(**Decision table, Maintainability, Gray box**) and the mutation gate.

### 7.1 The protocol

1. **Red first, per phase.** QA writes the failing tests before the phase's code
   exists; the failure must be an assertion, not an `ImportError`.
2. **Backend turns it green** and may not weaken, skip, `xfail` or rewrite a QA
   test. A test that encodes the wrong contract escalates to the architect.
3. **One behavioural assertion per test**, except where a sequence is the
   contract (the graph run, the merge), where the assertion is the invariant.
4. **Hermetic always** (`rules/testing.md`): no network, no `.env`, no Redis, no
   Postgres in `tests/`, no provider key. `tests/factories.build_settings`,
   `app.dependency_overrides`, fakes in `tests/factories.py`, structured fakes
   that answer by `response_model`.
5. **Async tests use `asyncio.run`** — no `pytest-asyncio` here (§3.10).
6. **Destructive Postgres fixtures scope their deletes** by a marker (gotcha 77).
7. **The owner map is the collision guard.** Two agents never touch one file.

| Owner | Files |
| --- | --- |
| QA-A | `tests/test_task_corpus.py`, `tests/test_retrieval_chunk_type.py`, `tests/test_task_hours.py`, `tests/test_synthesis.py` |
| QA-B | `tests/test_rag_wizard_schemas.py`, `tests/test_estimate_wizard_routes.py`, `tests/test_agent_live_phases.py`, `tests/test_agent_conductor.py`, `tests/test_estimate_agent_live_routes.py` |
| QA-C | `tests/test_graph_state.py`, `tests/test_graph_nodes.py`, `tests/test_graph_build.py`, `tests/test_graph_checkpointer.py`, `tests/test_estimate_graph_route.py`, `tests/test_graph_artifacts.py` |
| QA-D | `tests/test_streamlit_graph_tab.py`, `tests/test_graph_security.py`, `tests/test_graph_performance.py`, `tests/test_graph_maintainability.py` |
| BE-A | `scripts/build_task_corpus.py`, `data/task_corpus.json`, `app/generation/rag/task_hours.py`, `app/generation/rag/quality/synthesis.py`, `app/embedding_pipeline/store/repository.py`, `app/embedding_pipeline/chunking/structural.py` |
| BE-B | `app/generation/rag/schemas.py`, `app/generation/rag/prompt_builder.py`, `app/generation/rag/estimate_router.py`, `app/generation/agentic/*`, `app/generation/rag/agent_retrieval.py`, `app/domain/agent_estimation.py`, `app/domain/schemas/agent_trace.py`, `app/prompts/*` |
| BE-C | `app/domain/graph/*`, `app/domain/schemas/graph_estimation.py`, `app/routers/estimate_graph.py`, `app/main.py`, `scripts/run_graph_s13.py` |
| BE-D | `streamlit_graph_tab.py`, `streamlit_app_loader.py`, `exercises/session_13/*` |
| Architect | `specs/024–027`, `pyproject.toml` (`[tool.mutmut]`, deps), `app/config.py`, `docs/*`, `AGENTS.md`, `README.md`, `session13_report.md`, closeout |

### 7.2 The categories, as files

| Category | Files | What each proves |
| --- | --- | --- |
| **Unit** | `test_graph_state.py`, `test_graph_build.py`, `test_task_hours.py`, `test_synthesis.py`, `test_rag_wizard_schemas.py`, `test_graph_artifacts.py` | reducers, routing table, consensus arithmetic, `HourRange` boundaries, contract validators, deterministic mermaid/dot/report rendering |
| **Decision table** | `test_task_hours.py` (kind × reliability × range), `test_graph_nodes.py` (validation issue matrix), `test_agent_conductor.py` (flag reasons), `test_graph_build.py` (route table) | each rule set is total and ordered, one row per combination |
| **Integration** | `test_estimate_graph_route.py`, `test_estimate_wizard_routes.py`, `test_estimate_agent_live_routes.py`, `test_retrieval_chunk_type.py`, `test_graph_checkpointer.py` | HTTP status + body, overrides, `chunk_type` filtering, checkpoint tables (postgres-marked) |
| **Performance** | `test_graph_performance.py` | one retrieval per component; one span-sized event per node; no agent call when nothing is flagged; `asyncio.run` per operation, no event-loop reuse (gotcha 80) |
| **Security** | `test_graph_security.py` | transcript bounds, `estimation_id` length, no exception text or key in the body, hostile chunk text cannot flip `status` |
| **Maintainability** | `test_graph_maintainability.py` | `nodes.py` imports no `agentic`, the graph imports no `LLMWrapper` at module scope, no f-string prompt, `STATIC_TOPOLOGY` matches the compiled graph, `logfire` import is guarded |
| **Gray box** | `test_agent_live_phases.py`, `test_graph_nodes.py` (fake wrapper keyed on `response_model`, fake backend), `test_streamlit_graph_tab.py` | the wire contract: the exact `complete_structured` kwargs, the partial-update shapes, the rendered trace |
| **Mutation** | `scripts/mutation_s13.ps1` + `[tool.mutmut]` third scope | the decision logic actually fails when changed |

### 7.3 Per-phase test inventory (what QA writes first)

**A1/A2/A3.** `tests/test_task_corpus.py` (generator determinism: same seed, same
bytes; every task emits the frozen `BudgetComponent` keys; no PII), 
`tests/test_retrieval_chunk_type.py` (`chunk_types=["historical_task"]` excludes
`budget_component`, and `None` keeps today's behaviour), `tests/test_task_hours.py`
(compose text; consensus on a hand-computed neighbour set; empty neighbours →
`has_match=False`; dispersion 0 for one neighbour; distance weight floor),
`tests/test_synthesis.py` (`HourRange` inside/outside the CV threshold; single
neighbour; identical neighbours).

**B0/B1.** `tests/test_rag_wizard_schemas.py` (`TaskItem` → `WorkModule` →
`GenerateResult`; `TaskHoursEstimate.has_match` false implies no hours),
`tests/test_estimate_wizard_routes.py` (both routes: success shape, empty modules
422, 502 on a fake wrapper failure).

**B2/B3/B4/B5.** `tests/test_agent_schemas.py` extended
(`DeriveTaskHoursArgs`), `tests/test_agent_live_phases.py` (scripted client:
structure agent returns a tree with no hours; recovery agent only sees flagged
tasks; `max_iterations` honoured), `tests/test_agent_retrieval_backend.py`
extended (per-run `top_k`/threshold; `distance` present; `estimated_hours` `None`
passes through), `tests/test_agent_conductor.py` (merge rules; agent never called
when zero flagged — the cost guarantee), `tests/test_estimate_agent_live_routes.py`
(200 shape, 422 matrix, 503 without an OpenAI key, 502 without exception text).

**C1/C2/C3.** `tests/test_graph_state.py` (both/three annotations carry
`operator.add`; a minimal `StateGraph` compiles them to
`BinaryOperatorAggregate`; partial updates concatenate),
`tests/test_graph_nodes.py` (node order via a fake wrapper's call log; one
`BudgetMatch` per retrieved item; a component whose backend raises lands in
`errors` and the run still completes; each node returns only its own keys),
`tests/test_graph_build.py` (`route_on_status` table; compiled node set equals
`STATIC_TOPOLOGY`).

**C4.** `tests/test_graph_checkpointer.py` (`saver_conninfo` strips both driver
tokens and leaves a plain URL untouched; `open_checkpointer` is an async context
manager; the MemorySaver fallback is returned and labelled when the Postgres
saver cannot build), `tests/test_graph_observability.py` (no token → `configure`
returns and logs, never raises; import is lazy).

**C5.** `tests/test_estimate_graph_route.py` (200 shape with `checkpointer` and
`status`; `app.state.graph is None` → 503; a node raising → 502 generic;
validation matrix 99/100/50 000/50 001, `estimation_id` ≤128, unknown field),
`tests/test_graph_artifacts.py` (mermaid and dot are byte-stable; the report
contains every node and every error; `trace.jsonl` has one line per event; the
writer creates the directory and every file, and is idempotent on re-run).

**D1.** `tests/test_streamlit_graph_tab.py` (the pure helpers with fixtures; the
render with a fake client; **no value recomputed in the UI** — the rendered
duration equals the payload's; the tab imports without a Streamlit run).

### 7.4 The mutation gate

- **Third scope** in the existing single `[tool.mutmut]` block
  (`pyproject.toml:100-145`), driven by a new `scripts/mutation_s13.ps1`
  modelled on `scripts/mutation_s12.ps1`:
  - `source_paths` add: `app/generation/rag/task_hours.py`,
    `app/generation/rag/quality/synthesis.py`,
    `app/domain/graph/nodes.py`, `app/domain/graph/build.py`,
    `app/domain/graph/artifacts.py`, `app/domain/agent_estimation.py`.
  - `pytest_add_cli_args_test_selection` add: `tests/test_task_hours.py`,
    `tests/test_synthesis.py`, `tests/test_graph_nodes.py`,
    `tests/test_graph_build.py`, `tests/test_graph_artifacts.py`,
    `tests/test_agent_conductor.py`.
- `exercises` is already in `also_copy`; `data/task_corpus.json` is covered by
  `data`.
- **Gate:** ≥90% of the **mapped** mutants killed; every survivor triaged as
  killed-by-suite-but-mis-reported / equivalent / not worth killing. Run inside
  the container (gotcha 79): `docker compose exec api sh -c "cd /srv/app && rm
  -rf mutants && uv run mutmut run"`.
- **Do not mutate presentation code** (the Streamlit tab, the report renderer):
  mutating formatting proves nothing about logic.

### 7.5 Suite invariants

- Runtime stays in the same order of magnitude (today ~102 s with a cold
  reranker-free suite; the new files add no model load).
- No new test imports `openai`, `torch`, `streamlit`, `ragas` or touches a
  network. `logfire` is imported lazily inside `configure_logfire`.
- `tests/test_docs_links.py` green; every new spec linked from
  `specs/README.md` and `docs/decisions.md`.

---

## 8. Deliberate differences — do not converge

| # | Ours | Reference | Why |
| --- | --- | --- | --- |
| 1 | One `chunks` table + a `historical_task` chunk type | three tables / collections | Spec 015, gotcha 53: one index whose operator class matches one query |
| 2 | Hours as the unit | engineer-days with `HOURS_PER_DAY = 8` | D9; `GroundedEstimate.total_hours` is the product contract |
| 3 | No auth, no rate limiting | `require_estimate_key`, 10–15/min | Documented posture of this repo; the reference's auth tests do not port |
| 4 | `app/domain/` introduced for the conductor + graph only | a larger `domain/` tree | D4; one layer, two owners, not a wholesale re-layout |
| 5 | `retrieve(query=…)` embeds internally | `retrieve(query_embedding=…)` | `pipeline.py:180`; never pass a vector across the boundary |
| 6 | MemorySaver fallback labelled in the response | Postgres only, 503 | D6; a laptop run must not 503, silence must not hide non-resumability |
| 7 | `events` accumulator for the exported trace | Logfire spans only | D11; the deliverable must survive without a paid token |
| 8 | `asyncio.run` in tests | `@pytest.mark.asyncio` | No `pytest-asyncio` here (§3.10) |
| 9 | Streamlit tab + file bundle in `exercises/session_13/` | console trace only | Your instruction; the brief allows a console file |
| 10 | Reference stub reused only with `--stub` | same | Our real pipeline is the default; the stub's hours are illustrative, never evidence |

---

## 9. Acceptance criteria → evidence

| Criterion (brief / your instruction) | Proven by | Artefact |
| --- | --- | --- |
| Graph runs start to finish; endpoint returns estimate + status | `tests/test_graph_nodes.py`, `tests/test_estimate_graph_route.py`, one live run | `run_report.md`, `run_state.json` |
| Typed state with ≥1 accumulator reducer | `tests/test_graph_state.py` | `run_state.json` (three accumulators visible) |
| Five nodes are pure `state → partial update` | `tests/test_graph_nodes.py` (each node returns only its keys; the wrapper call log orders the run) | `trace.jsonl` |
| Checkpointer persists to project Postgres; each run has a `thread_id` | `tests/test_graph_checkpointer.py` (postgres-marked), route test, one live run | `checkpoint.txt` (`estimation_id`, table count) |
| Complete trace, one span per node | `test_graph_observability.py`, `test_graph_artifacts.py` | `logfire` trace link (if `LOGFIRE_TOKEN`) + `trace.jsonl` |
| Contract with the business backend unchanged | route returns hours + `status`, same field names as `GroundedEstimate` | `run_report.md` |
| `logs.txt` in `exercises/session_13/` | CLI/tab writer test + the recorded run | `logs.txt` |
| Graphs visible in the UI | `test_streamlit_graph_tab.py` + a manual check | the fifth tab |
| Export after each run | `test_graph_artifacts.py` (writer) + manual run | `runs/<timestamp>/` |

**Live verification commands** (Group D; the first two are billed):

```powershell
# 1. Corpus (embeddings are billed; idempotent on re-run)
docker compose exec api uv run python scripts/build_task_corpus.py --ingest

# 2. The recorded graph run (LLM calls are billed)
docker compose exec api uv run python scripts/run_graph_s13.py \
    exercises/session_13/sample_transcript_complex.txt \
    --estimation-id s13-complex \
    --out exercises/session_13/example_run_complex.txt

# 3. The tab
uv run streamlit run streamlit_app_loader.py     # fifth tab, "Estimation graph"
```

---

## 10. The run-artifact contract (`exercises/session_13/`)

Named `session_13` exactly as you asked; the Session-12 kit is `session-12`. Say
the word and I align them in the same change (one `git mv` plus two doc lines).

```
exercises/session_13/
  README.md                     the exercise brief in our words + how to run
  sample_transcript_complex.txt the brief's transcript (copy of the S12 one)
  logs.txt                      the canonical log of the latest recorded run
  example_run_complex.txt       the human-readable deliverable run
  runs/
    <YYYYMMDD-HHMMSS>-<estimation_id>/
      logs.txt                  this run's console log
      run_state.json            the terminal state (all accumulators)
      trace.jsonl               one JSON object per node event
      graph.mmd                 Mermaid topology of the compiled graph
      graph.dot                 Graphviz DOT of the same topology
      run_path.mmd              Mermaid of the executed path, with durations
      run_report.md             requirements → components → matches → estimate → status
      checkpoint.txt            estimation_id, checkpointer kind, table names
```

Rules for the bundle:

- **Built by a pure builder + one writer.** `app/generation/graph/artifacts.py`
  exposes `to_mermaid()`, `to_dot()`, `render_run_report(state, meta)`,
  `trace_records(state)` (pure) and `write_bundle(run_dir, state, meta)` (the
  only file I/O). Routers never call it; the CLI and the Streamlit tab do
  (D13).
- **Deterministic.** Same state ⇒ same bytes for `.mmd`, `.dot` and
  `trace.jsonl`; timestamps live in `meta` and are excluded from the pure
  builders' assertions.
- **`logs.txt` is written by the producer, not the API.** The CLI tees its own
  stdout; the tab writes its request/response lines. Both end with the summary
  line (`status`, `checkpointer`, duration, file list).
- **No secrets, no prompt text, no transcript body** in any artifact
  (`rules/qa.md`; `test_graph_security.py` asserts it).

---

## 11. Risks

1. **Scope: three sessions in one plan.** A + B + C + D is ~18–21 days. The
   largest risk is scheduling, not technique. If it must shrink, the only lever
   that does not break the graph is D3 → light contracts (saves ~2.5 days).
2. **The task corpus is data authoring.** 880 lines upstream; ours must match
   `BudgetComponent` and the frozen chunker template, or chunking silently drops
   tasks. A generated corpus that yields no `historical_task` chunks is worse
   than none — A1's test asserts the chunk count, not just the file.
3. **`gpt-4o` cost.** The generation node is the expensive one (2.50/10.00 per
   1M). A run is three LLM calls plus per-component search; budget it before the
   recorded run.
4. **Postgres-only checkpointer.** D6's fallback must be labelled in the response
   and the report, or a laptop run looks resumable when it is not.
5. **Dependency re-resolution.** Adding `langgraph` directly may move the pinned
   `1.2.22` and `langchain-core`; `logfire` pulls OpenTelemetry. Read the lock
   diff and rebuild the image (`docker compose build`), then re-run the suite
   inside the container.
6. **`LLMWrapper.complete_structured` has no `reasoning_effort`.** For `gpt-4o`
   that is fine; for a reasoning model it would silently drop the knob. If D7 is
   ever changed to a `gpt-5*` model, the wrapper needs the parameter first
   (gotcha 88's lesson: put provider knobs on the deployment, not the call).
7. **Two `search_budgets` names.** The agent tool
   (`agent_tools.search_budgets`) and the graph node (`nodes.search_budgets`) are
   different functions with different shapes. The trace and the report must not
   conflate them; the maintainability test pins the import direction.
8. **Trace completeness depends on the model's output.** If a node returns an
   empty requirement list, the graph still completes with `needs_review`; the
   report must say why, not print an empty section.
9. **Two billed operations.** Corpus ingestion (embeddings) and the recorded run
   (LLM). Each is a separate authorization.
10. **`exercises/session_13` naming drift** vs `session-12` (§10).

---

## 12. What I need from you, and what is already answered

**Answered 2026-11-29:** D1 (A→B→C), D3 (full wizard), D5 (trigger + render +
export), D7 (`gpt-4o-mini`/`gpt-4o`), D8 (Logfire + artifacts), D9 (hours).

**Recommendations to accept or override, one line each:**

1. **D2** — full synthesis port (generator + corpus + `task_hours` +
   `synthesis`), not a partial one?
2. **D4** — graph package at `app/domain/graph/` (introducing `app/domain/`), or
   under `app/generation/graph/`?
3. **D6** — MemorySaver fallback on SQLite, labelled `checkpointer: "memory"` in
   the response, or a hard 503?
4. **D10** — distance coercion for lexical-only neighbours
   (`chunk.distance or 1.0` inside the adapter only)?
5. **D11** — a third accumulator `events` for the exported trace, or Logfire
   only?
6. **D12** — the additive response fields (`node_events`, `graph_mermaid`,
   `checkpointer`, `duration_ms`) beyond the reference's seven?
7. **D14** — four specs (024 synthesis / 025 S12-live / 026 graph / 027 UI) or
   one?
8. **Kit name** — keep `exercises/session_13/` as you wrote it, or align with
   `session-12`?

Once these are answered the plan is approved and I start with A0 (specs) and the
red tests for A1.

---

## 13. Non-goals (explicitly out of scope)

- `origin/session_13_live`: `app/domain/graph/agents/`, `activity.py`,
  `personas.py`, `Command(goto)`, `Send` fan-out, `interrupt()` gates,
  `POST /graph/{id}/resume`, `GET /graph/{id}/state`, the Rails graph wizard.
- `estimator-web/` — not evidence for anything.
- Authentication, rate limiting, Redis-backed idempotency.
- The `session_10_live` multi-collection substrate: three chunk tables,
  migration `0004`, `collections.py`, advanced search, query transform, temporal
  decay.
- Migration `0005` / `halfvec` — one table, one matching operator class.
- Any change to `GroundedEstimate`, `EstimatedTask`, `EstimatedModule` or the
  `from-transcript` response shape.
- Parallel `search_budgets` (Send API), retries/backoff/timeouts/circuit
  breakers, HITL — the brief defers all of it to the live session.
- Porting reference numbers as ours (0.35 reliability, 8 h/day, 0.15
  contingency, 20 000 h ceiling) without measuring and documenting them.

---

## 14. The deferred item, now in scope

`AGENTS.md` gotcha 89, `specs/020` §Follow-ups and `docs/data-flows.md` all record
`task_corpus` + `task_hours` + synthesis as **pending**. This plan promotes them
to **Track A**, in the order those documents prescribe:

1. `data/task_corpus.json` + `historical_task` chunk type + ingestion.
2. `task_hours.py` (`compose_task_search_text`, `distance_weighted_consensus`,
   `estimate_one`, `estimate_all`).
3. `quality/synthesis.py` + `HourRange`.
4. Then the routes that consume them (Track B).

On completion, gotcha 89 is rewritten (not deleted) to say it is built, with the
paths and the tests that prove it, and `SYNTHESIS_ENABLED` stops being inert.

---

## Appendix A — reference inventory for this plan

| Freeze | Delta | What it gives us |
| --- | --- | --- |
| `session_11_live` @ `9f41307` | 34 files, +2278/−18 | `quality/synthesis.py` (106), `task_hours.py` (+15, 232 total), `data/task_corpus_contradictions.json`, `scripts/build_contradictions_s11.py` |
| `session_12_live` @ `4489a73` | 18 files, +1793/−462 | `estimate_agent.py` (108), `agent_estimation.py` (182), `agent_trace.py` (46), `agent_retrieval.py` (75), two new loop entry points, `derive_task_hours`, 681 test lines |
| `session_13` @ `4c23c2e` | 23 files, +1636/−68 | `app/domain/graph/{state,schemas,nodes,build,checkpointer,observability}.py` (48/52/267/49/42/48), `graph_estimation.py` (29), `estimate_graph.py` (60), `run_graph_s13.py` (143), `test_graph.py` (130), `test_state.py` (42) |
| `session_10_live` (substrate) | — | `task_hours`' corpus generator `scripts/build_task_corpus.py` (880 lines) and `data/task_corpus.json` (20,095 lines) |

`session_13_live` @ `c20b171` (29 files, +3458/−299) is priced for the next
session only.

## Appendix B — `[tool.mutmut]` and config edits this plan makes

- `pyproject.toml` dependencies: `langgraph`, `langgraph-checkpoint-postgres`,
  `logfire[fastapi,httpx]`.
- `[tool.mutmut]`: the third scope in §7.4, in the existing single block.
- `app/config.py`: `GRAPH_EXTRACTION_MODEL = "gpt-4o-mini"`,
  `GRAPH_GENERATION_MODEL = "gpt-4o"`, `LOGFIRE_SERVICE_NAME = "estimator"`;
  plus the `AGENT_*` block already present (`:125-149`).
- `.env.example`: the `AGENT_*` block (never added in Session 12), the three
  `GRAPH_*`/`LOGFIRE_*` keys, and a commented `LOGFIRE_TOKEN`.
- `docs/README.md:33`: correct "gotchas (1–97)" to the current range in the same
  sweep.
