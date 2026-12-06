# 029 — The Session-13 live graph: two human gates, a `Send` fan-out and an agent package

- **Status:** Implemented (feature complete; one gate open — see “Mutation gate”)
- **Date:** 2026-12-06
- **Scope:** `app/domain/graph/state.py` (keyed reducer + nine live fields),
  `app/domain/graph/agents/` (new package: `__init__`, `_common`, `classifier`,
  `structure`, `hours`, `analysis`, `proposal`, `gates`), `app/domain/graph/build_live.py`
  (new), `app/domain/graph/live_state.py` (new), `app/domain/graph/activity.py` (new),
  `app/domain/graph/personas.py` (new), `app/domain/graph/checkpointer.py`
  (pooled saver), `app/domain/graph/schemas.py` (+4 models),
  `app/domain/schemas/graph_estimation.py` (+7 live models),
  `app/routers/estimate_graph_live.py` (new), `app/main.py` (live graph + router),
  `app/dependencies.py` (`get_graph_activity`), `app/prompts/graph_agents/v1/`
  (new templates), `app/prompts/loader.py` (`render_graph_agent_system_prompt`),
  `app/config.py` (six `GRAPH_*` live keys), `pyproject.toml` (`psycopg-pool`)
- **Supersedes / Superseded by:** builds on spec 026; does not replace it

## Problem

Spec 026 shipped the estimation flow as a five-node linear `StateGraph` with a
conditional exit but no pauses, no fan-out and no per-task hours. The Session-13 live
class asks for the same flow as a pipeline of specialised agents with two explicit
human gates (`interrupt()` / `Command(resume=…)`), a `Send` fan-out over per-task
hours, and an agent package that decomposes the work.

The hard constraint is that `POST /v1/estimate/graph` and the fifth Streamlit tab must
keep working unchanged: the pre-work contract is already shipped and documented.

## Goals

- `state.py`: a KEYED reducer `merge_task_hours` on `(module, task)` — idempotent
  across a resume that re-enters a fan-out branch — plus the live fields
  (`complexity`, `reformulated_transcript`, `structure`, `approved_modules`,
  `gate1_decision`, `task_hours`, `analysis_report`, `gate2_decision`, `proposal`).
  The three pre-work `operator.add` accumulators are untouched.
- `agents/_common.py`: pure `modules_from_structure`, `flag_reason`,
  `recompute_estimate_totals`, `build_estimate` — hours only, no day conversion.
- `agents/{classifier,structure,hours,analysis,proposal,gates}.py`: each a pure
  `state -> partial update`, dependencies self-wired through module-level imports so a
  test can monkeypatch the seam.
- `build_live.py`: a SECOND compiled graph (`build_live_graph`) — star of gates, a
  `Send` fan-out, two `Command` handovers; the pre-work `build_graph` is not touched.
- Prompts live in `app/prompts/graph_agents/v1/*.j2`, never as Python strings.

## Non-goals

- Rewiring `POST /v1/estimate/graph` (the pre-work contract stays byte-compatible).
- The Session-14 supervisor (spec 030, Tracks A–C).
- Engineer-days, `HOURS_PER_DAY`, or any unit conversion.
- A new corpus or chunk type: the fan-out searches the existing `historical_task` chunks.

## Design

The live flow ships BESIDE the pre-work one, not on top of it. Two compiled graphs share
one `EstimationState` and one checkpointer; the routers namespace their thread ids
(`s13l:` for the live flow, the bare `estimation_id` for the pre-work one) so two
incompatible states never collide on a thread.

Recovery lives in the JOIN (`recover_and_handover`), not in each `Send` branch: one
gpt-5 loop over the flagged batch bounds concurrency the same way
`agent_estimation.agent_estimate_task_hours` does.

The gate discipline is load-bearing: `interrupt()` is called FIRST, before any state
write, because a resume RE-EXECUTES the node from the top. The keyed reducer is a
safety net, not the mechanism.

## Contract

```
POST /v1/estimate/graph/live
{"transcript": "<100..50000 chars>", "estimation_id": "<optional, <=128>"}
→ 200 GraphRunState {estimation_id, state: "paused"|"completed", pending_gate,
        complexity, structure, task_hours, estimate, analysis_report, proposal,
        status, errors, events}

POST /v1/estimate/graph/live/{estimation_id}/resume
{"decision": {"approved": bool, "modules": [...], "validated": bool,
              "estimate_overrides": {...}, "want_proposal": bool}}
→ 200 GraphRunState; 409 when nothing is pending

GET  /v1/estimate/graph/live/{estimation_id}/state
→ 200 GraphRunState; 404 unknown
```

Plus the stream trio (`/stream`, `/resume-stream`, `/progress`) and
`POST .../proposal`. 422 on a bad field; 503 when `app.state.live_graph is None`;
502 on a node/LLM failure with a generic body.

## Verification

Evidence recorded 2026-12-06 (host, hermetic — the L0–L5 checkpoint; the suite grew
further at L7 and after the tab rework, see the later blocks):

- `uv run pytest -q tests/test_graph_state_live.py` → 8 passed (keyed reducer, live
  fields, pre-work accumulators preserved).
- `uv run pytest -q tests/test_graph_agents.py` → 12 passed (pure helpers, hand-computed
  arithmetic).
- `uv run pytest -q tests/test_graph_agent_nodes.py` → 7 passed (four agent nodes,
  fake wrapper + fake `estimate_one`).
- `uv run pytest -q tests/test_graph_live_flow.py` → 6 passed (fan-out, exit router,
  live topology compiles, pre-work topology unchanged).
- `uv run pytest -q tests/test_graph_checkpointer_pool.py` → 5 passed, 1 skipped
  (pool shape, open/close on every exit path, close after a failed `setup`).
- `uv run pytest -q tests/test_graph_live_contract.py` → 15 passed (snapshot → public
  state, the derived `awaiting_human_review`, `progress_state`, `describe_node`, the
  in-process activity log, the routes over a fake graph, and the pre-work
  `POST /v1/estimate/graph` shape unchanged).
- `uv run pytest -q tests/test_graph_live_e2e.py` → 5 passed: the REAL compiled graph on
  a `MemorySaver` pauses at gate 1, runs the fan-out on resume, pauses at gate 2, and
  completes — with no duplicate `task_hours` rows, a rejected gate, and an override that
  re-derives the totals.
- `uv run pytest -q` → **1384 passed, 25 skipped, 3 warnings** at this checkpoint (was
  1322 passed, 24 skipped before this spec).
- `uv lock --check` → exit 0 after declaring `psycopg-pool` directly.
- `uv run pytest -q tests/test_docs_links.py` → 21 passed.
- Corpus ingest (billed, approved): `build_task_corpus.py --ingest` →
  `GET /embeddings/index/stats` → `{"documents": 31, "chunks": 215}`.

Evidence recorded 2026-12-06 (inside the `api` container, real Postgres):

- `TEST_DATABASE_URL=postgresql+psycopg://estimator:estimator@postgres:5432/estimator
  uv run pytest -q tests/test_graph_checkpointer_pool.py` → **6 passed**, including
  `test_a_real_pooled_saver_round_trips_a_checkpoint`: a checkpoint written through the
  pooled `AsyncPostgresSaver` reads back with `aget_state`.
- After `docker compose restart api`, `GET /openapi.json` lists all eight graph paths
  (the pre-work `/v1/estimate/graph` plus the seven live ones), and the log shows
  `live_graph_ready` — the live graph compiled against the real Postgres saver inside
  the container. `GET /v1/estimate/graph/live/<unknown>/state` → **404** (not 503),
  proving the graph is present and the route resolves.

Not verified yet: a real pause-and-resume across a **process restart** (the pause is
durable in Postgres, but no test kills the container mid-pause and resumes), and the
cross-encoder/`rerank=true` path inside the fan-out.

Evidence recorded 2026-12-06 (L7, after the tab + runner + docs; suite and tab
counts re-measured after the tab rework below):

- `uv run pytest -q tests/test_streamlit_live_graph_tab.py` → 59 passed (the tab's
  pure helpers, the error mapping, a string transcript, the pause card, the gate-aware
  resume payload, run recovery, the estimation report, and a structural check that the
  loader mounts the sixth tab).
- `time` `uv run pytest -q tests/test_graph_cli.py` → 7 passed (`--live`, `--decision`,
  `--proposal`, `resume_decision_for` for both gates, an unknown gate refused).
- `uv run pytest -q` → **1448 passed, 25 skipped, 3 warnings**.
- Billed live run (`--live --decision approve`, real OpenAI calls): 6 modules, 29 tasks,
  **993 h**, `grounded_task_ratio 0.931`, both gates paused and resumed. Trace at
  `exercises/session-13/demo_ciclo_completo_run.txt`.
- In-container `GET /openapi.json` → **37 paths / 38 operations**; all eight graph
  paths mounted; `live_graph_ready` logged.

### Mutation gate — NOT met (open)

`scripts/mutation_s13.ps1` (container, `--max-children 4`): **1989 mutants, 1185
killed, 804 survived → 59.6 %**, against a 90 % threshold. **The gate does not pass.**

Survivors by file: `graph/artifacts.py` 228, `graph/nodes.py` 198,
`rag/task_hours.py` 111, `agent_estimation.py` 100, `graph/agents/gates.py` 82,
`graph/live_state.py` 31, `graph/agents/_common.py` 25, `graph/build_live.py` 19,
`graph/build.py` 8, `quality/synthesis.py` 2.

Two facts, stated plainly rather than smoothed over:

1. **647 of the 804 survivors are in pre-existing Session-13 modules** (`artifacts`,
   `nodes`, `task_hours`, `agent_estimation`, `build`, `synthesis`) whose tests are in
   the selection. `MISSING-session13` / spec 026 record 86 % on those six files. This
   run cannot reproduce that, which means the *harness* differs (target list, test
   selection, or a mutmut version behaviour) — **not verified which**, and it must be
   investigated before this number is trusted as a regression either way.
2. **157 survivors are in the four new live modules**; the largest group is `gates.py`
   (82), whose body is mostly `interrupt()` payload dicts — a key/value typo in a dict
   is only killed by a test that asserts that exact key, and most of ours assert the
   gate *name* and the resumed state, not every payload field.

The script exits 0 regardless of the threshold (it prints the number and a reminder);
it does not enforce the gate. Enforcing it, and triaging the 804 survivors, is the
next step — do not lower the threshold to make it pass.

### The tab rework (2026-12-06, after manual testing against the stack)

Four defects found by the operator driving the sixth tab, each fixed test-first:

1. **Gate 1 read `approved`; the tab sent `validated`.** Gate 1 falls back to the
   proposed structure when `approved` is missing, so **Reject at gate 1 was a silent
   approve**. `build_resume_payload(action, gate=…)` now sends the shape each gate
   reads, and an `adjust` at gate 1 sends `modules` (gate 1 ignores
   `estimate_overrides`). AGENTS gotcha 107.
2. **Gate 1 never showed the structure under review.** `structure_rows` + `review_subject`
   render the proposed module→task tree; the header now reads "proposed structure: N
   modules, M tasks" instead of "total None over 0 tasks".
3. **`st.session_state` is not storage.** A Streamlit restart blanked the tab while the
   run sat in Postgres. Added **Open run** (`parse_run_id`, `loader`, `GET …/state`).
   Gotcha 108. Root cause of the operator's report: the resume POST never reached the
   API (verified in the access log), so no backend investigation would have found it.
4. **The estimate was gated on `pending_gate == final_review`,** so a COMPLETED run
   rendered nothing. `final_report` is now driven by the presence of the estimate.
   Gotcha 110.

Also: `LIVE_TIMEOUT_S = 900` (a real resume is 2–3 min; 180 s aborted healthy runs),
`st.spinner` on start and resume (gotcha 109), and the CLI's doubled `s13l:s13l-`
prefix removed.

Evidence: `tests/test_streamlit_live_graph_tab.py` → **67 passed**; full suite →
**1459 passed, 25 skipped**. Against the real run `2433845c-f544-4ab0-9cf4-8d647a0151f7`:
completed / validated / 6 modules / 27 tasks / **1173 h** / 27-of-27 grounded; the
Markdown report is 8,184 chars and its module subtotals sum to 1173 (pinned by a test).

### The run bundle (2026-12-06, after the operator asked where the trace was)

Ran the flow three times and found no trace under `exercises/`. Two causes, both fixed:

1. **`GraphRunState` dropped the `events` accumulator.** The graph recorded one event
   per node, and the router never exposed them, so nothing a client received could be
   written as a trace. `events: list[dict]` is now part of the contract; the live run
   `2433845c-…` returns **73** events after the fix.
2. **The sixth tab wrote nothing to disk.** `export_run_bundle` plus a **Save run
   bundle** button now write `exercises/session-13/runs/<stamp>-<id>/` with
   `trace.jsonl` (one line per event), `run_state.json` (the response verbatim),
   `estimate.md` (the report), `checkpoint.txt` (id / state / pending gate / thread) and
   `logs.txt` (node trace + activity + errors). The CLI's `--live` path delegates to the
   same writer, so a CLI run and a UI run leave identical files (gotcha 111).

This folder is `session-13`: the live flow's kit keeps its artifacts where they have
always been. Session 14's supervisor has its own kit at `exercises/session-14/` (spec
030), so the two flows do not share a runs directory.

## Follow-ups

- Mutation gate: enforce the threshold in `scripts/mutation_s13.ps1` (it currently
  prints and exits 0 regardless), then triage the 804 survivors — 647 are pre-existing
  S13 targets and 157 are the new live modules (see “Mutation gate”).
- A container-restart-during-pause test for the live flow.
- Spec 030 (Session 14 supervisor) builds on this state and this checkpointer.
