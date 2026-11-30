# Session 13 report — the estimation flow as a LangGraph graph

**Status:** implemented and green. Two items remain **pending** and are named
plainly at the end: the billed live run, and the mutation gate (which needs the
Linux container).

## What was built, in the order the plan committed to

The gap analysis (`docs/instrucctions-missing/MISSING-session13.md`) found that the
Session-13 graph depends on two things this repo lacked: the deferred synthesis
substrate and the `session_12_live` two-phase agent. The plan
(`session_13_plan.md`, approved 2026-11-29) ordered **A → B → C → D**. All four
tracks landed.

### Track A — synthesis substrate (spec 024)

- `scripts/build_task_corpus.py` — a seeded, deterministic generator of a
  task-level historical corpus (14 budgets → 155 tasks), emitted as our
  `BudgetComponent` shape so the frozen structural chunker consumes it unchanged.
- `data/task_corpus.json` — the generated corpus (seed 1300).
- `HISTORICAL_TASK` chunk type in the one `chunks` table; `chunk_type` threaded
  through `persist_document_with_chunks` and `RagIngestService`; an optional
  `chunk_types` predicate on `ChunkStore.search` / `search_lexical` and on
  `retrieve()`.
- `app/generation/rag/task_hours.py` — `compose_task_search_text`,
  `distance_weighted_consensus`, `estimate_one`, `estimate_all`. No match →
  `has_match=False`, never an invented `0`.
- `app/generation/rag/quality/synthesis.py` — `HourRange` / `synthesize_range` on
  the coefficient of variation. `SYNTHESIS_ENABLED` now has its consumer.

### Track B — `session_12_live` parity (spec 025)

- The deterministic wizard: `GenerateResult`, `TaskHoursResult`, `WorkModule`,
  `TaskItem`, `TaskHoursEstimate`, `TaskNeighbor`; `/v1/estimate/stages/structure`
  and `/v1/estimate/tasks/hours`.
- `app/generation/rag/agent_retrieval.py` — `make_retrieval_backend` over
  `retrieve()`, restricted to `historical_task`, carrying `distance` and
  `estimated_hours`.
- The two-phase agent: `run_structure_agent`, `run_task_hours_recovery_agent`,
  the `derive_task_hours` tool (`search_budgets` + consensus), and
  `/v1/estimate/agent/structure` + `/v1/estimate/agent/hours`.
- `app/domain/agent_estimation.py` — the conductor; the merge never overwrites a
  grounded row and the agent is never invoked when nothing is flagged.
- `app/domain/schemas/agent_trace.py` — the trace moved to a shared contract so
  `rag` schemas carry it without importing the `agentic` sibling.

### Track C — the LangGraph graph (spec 026)

- `app/domain/graph/state.py` — `EstimationState` TypedDict with **three**
  `operator.add` reducers (`budget_matches`, `errors`, `events`).
- `app/domain/graph/nodes.py` — five async `state → partial update` nodes, each in
  a Logfire span (guarded), each appending a `NodeEvent`; `search_budgets`
  sequential with a per-component soft-fail.
- `app/domain/graph/build.py` — `build_graph(checkpointer)` + the Level-3
  conditional exit `route_on_status`.
- `app/domain/graph/checkpointer.py` — `AsyncPostgresSaver` over `DATABASE_URL`
  (driver token stripped), with `saver_conninfo` / `is_postgres`.
- `app/domain/graph/observability.py` — `configure_logfire` (no-op without a token,
  never raises).
- `app/routers/estimate_graph.py` — `POST /v1/estimate/graph`; `lifespan` builds the
  graph and falls back to a labelled `MemorySaver` on SQLite/unreachable Postgres.
- `scripts/run_graph_s13.py` — `--memory`, `--stub`, `--out`, `--export-dir`,
  `--no-export`.

### Track D — UI tab and run artifacts (spec 027)

- `streamlit_graph_tab.py` — a fifth tab that posts `/v1/estimate/graph`, renders
  the estimate / node trace / Mermaid graph, and writes the run bundle. A client:
  it recomputes nothing.
- `app/domain/graph/artifacts.py` — the pure builders (`to_mermaid`, `to_dot`,
  `trace_records`, `render_run_report`) and the one `write_bundle`.
- `exercises/session-13/` — README + `sample_transcript_complex.txt`; the bundle
  layout (`logs.txt`, `trace.jsonl`, `graph.mmd`, `graph.dot`, `run_path.mmd`,
  `run_report.md`, `run_state.json`, `checkpoint.txt`) is written per run under
  `runs/<timestamp>/`, which is gitignored.

## Evidence

- `uv run pytest -q` → **1322 passed, 24 skipped, 3 warnings in 50.81s** (the 24
  skips are the three opt-in Postgres files).
- `uv run pytest -q tests/test_docs_links.py` → **21 passed**.
- `uv run pytest -q` on the Track-A files → **28 passed**; Track-B files → **22
  passed**; Track-C + D files → **29 passed**; maintainability + CLI → **6 passed**.
- `uv lock --check` → exit 0.
- `uv run python -c "import langgraph, langgraph.checkpoint.postgres, logfire"` →
  ok.
- `uv run python scripts/run_graph_s13.py --help` → exits 0.
- `uv run python scripts/build_task_corpus.py --generate-only` → `wrote 14 budgets
  / 155 tasks to data/task_corpus.json (seed 1300)`.
- `docker compose config --quiet` → exit 0 (the compose file still parses with the
  new dependency set).
- Lifespan, exercised offline: a `TestClient` startup with the SQLite default logs
  `graph_init_fallback reason='DATABASE_URL is not Postgres; using MemorySaver'`,
  `application_started checkpointer=memory`, and `GET /health` returns 200 — pinned
  by `test_lifespan_builds_the_graph_with_the_labelled_fallback`.

## Test inventory (the categories rules/testing.md asks for)

- **Unit** — `test_graph_state.py`, `test_graph_build.py`, `test_task_hours.py`,
  `test_synthesis.py`, `test_rag_wizard_schemas.py`, `test_graph_artifacts.py`,
  `test_task_corpus.py`, `test_retrieval_chunk_type.py`.
- **Decision table** — `route_on_status` (build), the reducer concat (state), the
  consensus weights (task_hours), the synthesis CV boundary (synthesis), validation
  status (graph nodes).
- **Integration** — `test_estimate_graph_route.py`, `test_estimate_wizard_routes.py`,
  `test_estimate_agent_live_routes.py`, `test_graph_checkpointer.py`.
- **Security** — `test_graph_security.py`: the transcript bounds (99/100/50 000/
  50 001), `estimation_id` ≤ 128, unknown fields rejected, and a 502 whose body
  carries neither the exception text nor a key — on both `/v1/estimate/graph` and
  `/v1/estimate/agent/hours`. Plus the one that matters: an injection-style
  transcript and a chunk whose text claims `status=validated` cannot flip the
  deterministic `status`, because `_validate` reads numbers.
- **Performance** — `test_graph_performance.py`: exactly three LLM calls per graph
  run regardless of component count, one retrieval per component, one `NodeEvent`
  per node, one retrieval per task in `estimate_all`.
- **Maintainability** — `test_graph_maintainability.py` (no `agentic` import in the
  graph, local wrapper wiring, prompts in J2, guarded logfire import).
- **Gray box** — `test_agent_live_phases.py` (scripted fake Responses client, the
  `call_id` echo, `max_iterations`), `test_graph_nodes.py` (fake wrapper keyed on
  `response_model`, fake backend).
- **CLI** — `test_graph_cli.py`.

## Deliberate differences from the reference (recorded in spec 026/§8 of the plan)

- Hours, not engineer-days (the product unit).
- A third reducer (`events`) so the trace survives without a Logfire token.
- A labelled `MemorySaver` fallback instead of a hard 503 on SQLite.
- One `chunks` table with a `historical_task` chunk type, not two tables.
- No auth / rate limiting (this repo's documented posture).

## Pending — named, not hidden

1. **The billed corpus ingestion.** Ingesting the task corpus (embeddings) is the
   one billed operation still outstanding. Without it every component is unbudgeted
   and every run lands `needs_review` (observed: 4 components, 0 matches). Command:
   `docker compose exec api uv run python scripts/build_task_corpus.py --ingest`.
2. **The mutation gate.** `scripts/mutation_s13.ps1` and the `[tool.mutmut]`
   third scope are in place, but `mutmut` does not run on native Windows (gotcha
   79) and the container run was not executed here. `scripts/mutation_s13.ps1
   -DryRun` prints the exact container command.

## Live verification against the compose stack (2026-11-29)

Run by the assistant to verify the transcript-widget fix end to end — one graph
call, so it billed three LLM completions (`gpt-4o-mini` ×2, `gpt-4o` ×1):

```
POST /v1/estimate/graph  {"transcript": <exercises/session-13/sample_transcript_complex.txt>}
→ 200 · checkpointer: postgres · status: needs_review
  requirements: 4 | components: 4 | budget_matches: 0
  node_events: extract_requirements, classify_components, search_budgets,
               generate_estimate, validate_and_consolidate
```

This also closes the third open item: the **real `AsyncPostgresSaver`** path now
has live evidence. The checkpointer created `checkpoints`, `checkpoint_writes`,
`checkpoint_blobs` and `checkpoint_migrations` in the project Postgres (14
checkpoint rows after that run), and the terminal state is readable by
`thread_id`:

```
aget_state({"configurable": {"thread_id": "chatbug-check"}})
→ status needs_review · 4 requirements · 5 node events · next ()
```

`budget_matches: 0` is the expected consequence of the corpus not being ingested
(pending item 1), not a code fault: the validation node reports the ungrounded
components and sets `needs_review`.

## Fixed during review: the graph tab rendered the transcript as a character list

The first UI run showed
`['\ufeff', 'R', 'e', 'u', 'n', ...]` in the **Meeting transcript** box. Two bugs:

- `value=list(st.session_state.get(...) or "")` — `list(str)` is a list of
  characters. Replaced by `initial_transcript()`, which returns one string, and
  `render_graph_tab` now seeds the widget with it.
- The kit transcripts are copies of the Session-12 files, which carry a UTF-8
  BOM, so the transcript began with `\ufeff`. Every transcript read now uses
  `encoding="utf-8-sig"` (the two CLIs and the tab), and
  `exercises/session-13/`'s copy was rewritten BOM-free.

Guarded by `tests/test_streamlit_graph_tab.py`: the real render is driven with a
fake `streamlit` module and the widget value is asserted to be a `str`; a
structural test asserts `value=list(` is absent. Re-introducing the bug was
checked to fail that assertion. Recorded as `AGENTS.md` gotcha 100.

## Fixed during review: the graph tab printed a raw connection error

The second UI report was `Graph run failed: [Errno 111] Connection refused` while
the `api` container restarted. The run was fine once `api` came back, but the
message was the same defect Session 12 fixed in the agent tab: a raw exception repr
where the user needs a cause and a next step.

`streamlit_graph_tab.describe_graph_error` now covers an unreachable host (names the
URL and suggests `docker compose ps`), 422 (surfaces the offending field and the
100-character minimum), 503 (**graph could not be built at startup** — which is the
graph route's 503, *not* the agent's "no OpenAI key" 503), 502, 500, and any
unexpected status. The generic 502/500 bodies are not quoted back; the message points
at `docker compose logs api`. The status also appears as a caption.

Covered by six tests in `tests/test_streamlit_graph_tab.py`, one of which drives the
real render with a failing poster and asserts the raw `Errno 111` never reaches the
screen. Recorded as `AGENTS.md` gotcha 101.


## Files

Implementation under `app/domain/` (new), `app/generation/rag/` (`task_hours`,
`agent_retrieval`, `prompt_builder`, `quality/synthesis`), `app/routers/estimate_graph.py`,
`streamlit_graph_tab.py`, `scripts/{build_task_corpus,run_graph_s13,mutation_s13}.py`,
`data/task_corpus.json`, `exercises/session-13/`, four prompt families, and specs
024–027. Docs touched: `README.md`, `AGENTS.md` (layout, flow table, endpoints,
gotcha 89 rewritten, gotcha 99 new, counts), `docs/{README,architecture,decisions,
data-flows,data-model,glossary,operations}.md`, `specs/README.md`, `.env.example`.

`docs/architecture.md` gained the five new route rows, a corrected OpenAPI path
count (30, not 25), the `app/domain/` layer, two state rows for the checkpointer,
four degradation rows, and a session-13 subsystem list. `docs/operations.md` gained
the manual graph runbook and the artifact table rows. `docs/glossary.md` gained a
Session-13 vocabulary section.
