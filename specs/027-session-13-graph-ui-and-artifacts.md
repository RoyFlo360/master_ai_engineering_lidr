# 027 — The graph tab and the exported run bundle

- **Status:** Implemented
- **Date:** 2026-11-29
- **Scope:** `streamlit_graph_tab.py` (new), `streamlit_app_loader.py` (fifth tab),
  `app/domain/graph/artifacts.py` (the pure builders + `write_bundle`),
  `exercises/session-13/` (new kit + recorded run), `tests/test_streamlit_graph_tab.py`
  (new), `tests/test_graph_artifacts.py` (new)
- **Supersedes / Superseded by:** —

## Problem

The graph's run facts (status, trace, topology, estimate) live only in a JSON
response and, if a token is set, in Logfire. The brief asks for "a complete trace
of an execution"; the operator asked for `logs.txt` and the graphs to be written
into a Session-13 folder after each run, and for the graph to be visible in the
UI, not only in console output.

Today there is no graph tab (`streamlit_app_loader.py:166` has four), and no
artifact writer.

## Goals

- `streamlit_graph_tab.py`: pure helpers (`build_graph_payload`, `summarise_run`,
  `node_rows`, `trace_rows`, `mermaid_of`, `dot_of`) plus
  `render_graph_tab(*, base_url, client=None, poster=None)`, following
  `streamlit_rag_tab.py`'s shape — widget calls inside the render function, never
  at import.
- A fifth tab in `streamlit_app_loader.py` that posts `/v1/estimate/graph`,
  renders the estimate, components, budget matches, node events, the Mermaid
  graph, `checkpointer`, `status`, and the export path.
- `exercises/session-13/` holding `logs.txt`, `example_run_complex.txt`,
  `run_report.md`, `trace.jsonl`, `graph.mmd`, `graph.dot`, `run_state.json`,
  `checkpoint.txt`, plus `runs/<timestamp>/` per run. The kit root carries the
  committed deliverable; `runs/` is gitignored.
- `app/domain/graph/artifacts.py`: pure builders (`to_mermaid`, `to_dot`,
  `render_run_report`, `trace_records`) and one writer (`write_bundle`). Routers
  never call it; the CLI and the tab do.

## Non-goals

- Any mutation of presentation code (the tab, the report renderer) — mutating
  formatting proves nothing about logic.
- The tab writing to a path outside `exercises/session-13/`.
- Secrets, prompt text or transcript body in any artifact.
- A second implementation of a number: the tab renders what the API returned,
  byte-for-byte.

## Design

The tab is a **client**: it recomputes nothing (spec 023's rule). The bundle is
written by the producer — the CLI tees its stdout into `logs.txt`, the tab writes
its request/response lines — so the API stays free of file I/O
(`rules/development.md`: routers do not do I/O).

Artifacts are deterministic: same state ⇒ same bytes for `.mmd`, `.dot`,
`trace.jsonl`; timestamps live in `meta` and are excluded from the pure builders'
assertions.

## Contract

```python
# artifacts.py
def to_mermaid(topology: dict) -> str
def to_dot(topology: dict) -> str
def trace_records(state: dict) -> list[dict]
def render_run_report(state: dict, meta: dict) -> str
def write_bundle(run_dir: Path, state: dict, meta: dict) -> list[Path]

# streamlit_graph_tab.py
def build_graph_payload(*, transcript, estimation_id=None, **knobs) -> dict
def summarise_run(body: dict) -> dict
def node_rows(body: dict) -> list[dict]
def trace_rows(body: dict) -> list[dict]
def render_graph_tab(*, base_url, client=None, poster=None) -> None
```

## Verification

Evidence recorded 2026-11-29:

- `uv run pytest -q tests/test_streamlit_graph_tab.py tests/test_graph_artifacts.py` → green (pure helpers, bundle export, deterministic topology).
- `uv run python -m py_compile streamlit_graph_tab.py streamlit_app_loader.py` → clean.
- `streamlit_graph_tab.export_bundle(body, export_root=tmp)` writes `run_report.md`, `trace.jsonl`, `graph.mmd` and the rest of the bundle.

Not verified: a manual click-through against the live compose stack and a real recorded run (billed); the tab is a client and recomputes nothing, which the helper tests pin.

## Follow-ups

- The recorded run and `session13_report.md` belong to the closeout, after the two
  billed operations are authorized.
