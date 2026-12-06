# Session 13 — the estimation flow as a LangGraph graph

Session 12 drove the estimation flow with a hand-written reason→act→observe loop. It
works, but it gets awkward the moment the workflow has several fixed steps, a
branch, or a need to persist and inspect state. This session re-expresses that flow
as an explicit **LangGraph `StateGraph` inside the AI service**. From the outside
nothing changes: the service still receives a transcript and returns a structured
estimate with a `status`. The business backend never learns what is underneath.

## The graph

```
START → extract_requirements → classify_components → search_budgets
      → generate_estimate → validate_and_consolidate → (conditional) → END
```

- `extract_requirements`: transcript → a flat list of requirements (structured LLM
  call through `LLMWrapper`).
- `classify_components`: requirements → components with a category.
- `search_budgets`: for each component, retrieve historical task hours **one after
  another** (reuses the S9/S10 retrieval restricted to `historical_task` chunks).
- `generate_estimate`: consolidate the references into an hours estimate.
- `validate_and_consolidate`: deterministic guardrails + the output `status`
  (`validated` / `needs_review`).

The five nodes are pure `state → partial update` functions. The shared state is a
`TypedDict` with three accumulator reducers (`budget_matches`, `errors`,
`events`) merged with `operator.add`.

## Files (in this repo)

| File | What it is |
| --- | --- |
| `app/domain/graph/state.py` | the typed state + the three reducers |
| `app/domain/graph/nodes.py` | the five nodes, each in a Logfire span, each appending a `NodeEvent` |
| `app/domain/graph/build.py` | `build_graph(checkpointer)` + the Level-3 conditional exit |
| `app/domain/graph/checkpointer.py` | `AsyncPostgresSaver` over the project Postgres, with a labelled `MemorySaver` fallback |
| `app/domain/graph/observability.py` | Logfire configuration (no-op without a token) |
| `app/domain/graph/artifacts.py` | the run-artifact builders + the one bundle writer |
| `app/routers/estimate_graph.py` | `POST /v1/estimate/graph` |
| `scripts/run_graph_s13.py` | run the graph and print/write the trace |

## How to run

The service in `docker compose` is called `api`. The graph's real retrieval needs
the historical-task corpus ingested (embeddings are billed):

```bash
# Ingest the task corpus once (idempotent on re-run).
docker compose exec api uv run python scripts/build_task_corpus.py --ingest

# Deliverable run: real retrieval + Postgres checkpointer + Logfire.
docker compose exec api uv run python scripts/run_graph_s13.py \
    --transcript exercises/session-13/sample_transcript_complex.txt \
    --out exercises/session-13/example_run_complex.txt
```

Partial-offline smoke (no DB, canned retrieval; still needs `OPENAI_API_KEY` for the
extract/classify/generate nodes):

```bash
uv run python scripts/run_graph_s13.py --memory --stub
```

Or use the **Estimation graph (LangGraph)** tab in the Streamlit client
(`streamlit_app_loader.py`): it runs the graph and writes the same bundle.

## The run bundle

Each run writes, into `exercises/session-13/runs/<timestamp>-<id>/`:

| File | What it holds |
| --- | --- |
| `logs.txt` | the run log (status, checkpointer, node messages, errors) |
| `run_state.json` | the terminal state (all accumulators) |
| `trace.jsonl` | one JSON record per node event |
| `graph.mmd` | the compiled topology as Mermaid |
| `graph.dot` | the same topology as Graphviz DOT |
| `run_path.mmd` | the nodes that actually ran, with durations |
| `run_report.md` | requirements → components → matches → estimate → status |
| `checkpoint.txt` | the `estimation_id` / `thread_id` and the checkpointer kind |

`example_run_complex.txt` is the committed **pre-work** deliverable: a real billed run over
`sample_transcript_complex.txt` — 4 components, 20 budget matches, **135 h**, validated
with 0 issues. `runs/` is gitignored (regenerated on every run).

What is also committed: `demo_ciclo_completo_run.txt`, the recorded trace of the Session-13
**live** flow — a real run that paused at both gates and resumed.

## "Done" criteria

- The graph runs start to finish; the endpoint returns the estimate with its
  `status`; the contract with the business backend is unchanged.
- The state is typed and has accumulator reducers.
- The five nodes are pure functions that return partial updates.
- The checkpointer persists to the project Postgres, and each run has a
  `thread_id`; a laptop/SQLite run falls back to `MemorySaver` and says so.
- A complete trace exists, one span per node (Logfire) plus the exported bundle.

## Tests

Network-free and DB-free: `MemorySaver` + a scripted fake `LLMWrapper` + a fake
retrieval backend.

```bash
uv run pytest -q tests/test_graph_state.py tests/test_graph_nodes.py tests/test_graph_build.py \
    tests/test_graph_checkpointer.py tests/test_graph_artifacts.py tests/test_estimate_graph_route.py
```

## The live flow (Session 13 live)

The same folder hosts the multi-agent flow at `/v1/estimate/graph/live`: classifier →
structure → **gate 1** → per-task `Send` fan-out → recovery join → analysis → **gate 2**
→ optional proposal. It pauses at each gate (`status = "awaiting_human_review"`) and
resumes from the checkpointer.

```bash
# One live run, both gates auto-approved, writing the recorded pause+resume trace.
docker compose exec api uv run python scripts/run_graph_s13.py --live \
    --transcript exercises/session-13/demo_ciclo_completo.txt \
    --decision approve \
    --out exercises/session-13/demo_ciclo_completo_run.txt
```

| File | What it is |
| --- | --- |
| `demo_ciclo_completo.txt` | the live demo transcript (an invoice-management brief) |
| `demo_ciclo_completo_run.txt` | its recorded run: modules → tasks → hours, both human decisions, the reliability report |

The live flow ships beside the pre-work one: `POST /v1/estimate/graph` and the
`example_run_complex.txt` deliverable are unchanged.