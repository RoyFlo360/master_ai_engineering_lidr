# 026 — The estimation flow as a LangGraph `StateGraph`

- **Status:** Implemented
- **Date:** 2026-11-29
- **Scope:** `app/domain/graph/` (new package: `__init__.py`, `state.py`,
  `schemas.py`, `nodes.py`, `build.py`, `checkpointer.py`, `observability.py`,
  `artifacts.py`), `app/domain/schemas/graph_estimation.py` (new),
  `app/routers/estimate_graph.py` (new), `app/main.py` (lifespan wiring),
  `app/config.py` (`GRAPH_*`, `LOGFIRE_SERVICE_NAME`), `scripts/run_graph_s13.py`
  (new), `pyproject.toml` (`langgraph`, `langgraph-checkpoint-postgres`,
  `logfire[fastapi,httpx]`)
- **Supersedes / Superseded by:** —

## Problem

Session 12's agent is a hand-written loop (`app/generation/agentic/agent_loop.py`).
It works, but the flow — requirements → components → per-component search →
consolidate → validate — is implicit in Python control flow, with no typed shared
state, no persistence, and no per-step trace. The Session-13 brief asks for that
flow as an explicit graph: typed state with accumulator reducers, five pure
nodes, a conditional exit, a Postgres checkpointer, and a span per node.

Today none of it exists: `Test-Path app\domain` → `False`; `langgraph` is only a
transitive lock entry via `langchain`; `langgraph-checkpoint-postgres` and
`logfire` are absent; `app/main.py` mounts nine routers and stores no graph on
`app.state`.

## Goals

- `app/domain/graph/state.py`: `Component`, `BudgetMatch`,
  `EstimationState(TypedDict, total=False)` with **three** `operator.add`
  reducers — `budget_matches`, `errors`, and `events` (the third powers the
  exported trace, spec 027).
- `nodes.py`: five async `state -> partial update` functions, each inside
  `logfire.span("node: …")`, each appending a `NodeEvent`; `search_budgets` runs
  per component **sequentially** and soft-fails one component into `errors`.
- `build.py`: `build_graph(checkpointer=None)` + `route_on_status` conditional
  edge (`validated` / `needs_review`, both to `END`).
- `checkpointer.py`: `saver_conninfo` strips `+psycopg`/`+asyncpg`;
  `open_checkpointer()` over `AsyncPostgresSaver`, with a labelled `MemorySaver`
  fallback when Postgres is unavailable.
- `observability.py`: `configure_logfire(app)` — never raises, no-op without a
  token.
- `POST /v1/estimate/graph` → `{estimation_id, checkpointer, status, estimate,
  requirements, components, budget_matches, errors, node_events, graph_mermaid,
  duration_ms}`.
- `scripts/run_graph_s13.py` CLI with `--memory`, `--stub`, `--out`, `--json`,
  `--no-export`.

## Non-goals

- Parallel `search_budgets` (Send API), retries/backoff/timeouts, `interrupt()`,
  trace-driven optimisation — the brief defers all of it to the live session.
- `session_13_live`'s agent package, `Command(goto)`, keyed reducers,
  `/graph/{id}/resume`, `/graph/{id}/state`.
- Engineer-days. The graph speaks **hours** (the product unit).
- Any change to `GroundedEstimate` or the `from-transcript` chain.

## Design

The graph is a **conductor**: it composes `generation/rag` retrieval (via
`make_retrieval_backend`, spec 025) and `generation/agentic`/`llm_wrapper`
generation, so it lives under `app/domain/` beside the agent conductor. Nodes
self-wire dependencies through local `from app.dependencies import …` imports so
tests can monkeypatch them and the nodes stay pure.

The third reducer `events` is the deviation from the reference and the reason the
deliverable survives without a Logfire token: every node appends a `NodeEvent`
(dict) to state, so `trace.jsonl`, the Mermaid path and the report are derived
from state, testable hermetically. Logfire spans remain for the brief's Level-2
requirement.

The checkpointer is Postgres in compose and `MemorySaver` on a laptop/test; the
response names which one ran so non-resumability is visible.

## Contract

```
POST /v1/estimate/graph
{"transcript": "<100..50000 chars>", "estimation_id": "<optional, <=128>"}
→ 200 {estimation_id, checkpointer, status, estimate, requirements,
        components, budget_matches, errors, node_events, graph_mermaid, duration_ms}
```

422 on a bad field; 503 when the graph could not be built (`app.state.graph is
None`); 502 on a node/LLM failure (generic body).

## Verification

Evidence recorded 2026-11-29:

- `uv run pytest -q tests/test_graph_state.py tests/test_graph_build.py tests/test_graph_nodes.py tests/test_graph_checkpointer.py tests/test_graph_observability.py tests/test_estimate_graph_route.py tests/test_graph_artifacts.py tests/test_graph_maintainability.py tests/test_graph_cli.py` → green.
- `uv run pytest -q` → **1289 passed, 24 skipped, 3 warnings** (before the last two maintainability/CLI files; both green on their own run).
- `uv run python scripts/run_graph_s13.py --help` → exits 0.
- Dependencies installed and importable: `uv run python -c "import langgraph, langgraph.checkpoint.postgres, logfire"` → ok.

Not verified: a live graph run against the real corpus and a real Postgres checkpointer (both billed / need the stack up). The MemorySaver fallback and the per-node Logfire spans run locally without a token and are covered by the tests above.

## Follow-ups

- `session_13_live` (HITL, fan-out) builds on this graph.
