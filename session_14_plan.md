# Session 14 plan — Session-13 live parity first, then the supervisor, least privilege and human-in-the-loop

- **Status:** **APPROVED 2026-12-06 — implementation started, tests first (TDD).**
  Every open question is answered (§5.1): the live route prefix is
  `/v1/estimate/graph/live/…`, the single recording run is authorized, the pending
  corpus ingest is approved, and the happy-path fixture is engineered against the
  ingested corpus. No plan-level question remains.
- **Sources:**
  - `docs/instrucctions-missing/instructions_session14.md` — the brief, **6,772
    characters**, including the `# "Definition of Done" Criteria` section.
  - `docs/instrucctions-missing/MISSING-session14.md` — the gap analysis, §0–§16
    plus the 2026-12-06 reconciliation.
  - `session_13_plan.md` — the plan this one is shaped after.
- **Baseline (measured 2026-12-06):** branch `session-14-2026-09`, HEAD `393fb25`
  "update docs" (2026-11-30), tree clean.
  `uv run pytest -q` → **1322 passed, 24 skipped, 3 warnings in 125.35s**
  (24 skips = the three `postgres`-marked files, gated on `TEST_DATABASE_URL`).
  `uv run pytest -q tests/test_docs_links.py` → 21 passed.
- **Reference freezes:**
  - `origin/session_13_live` @ `c20b171` "session 13 completed" (2026-07-17) —
    **Track L** (ships first): 29 files, +3458 / −299.
  - `origin/session_14` @ `d5830a0` "exercise solved" (2026-07-20) — **Tracks A–C**
    (ships second): 27 files, +3758 / −5, and its base **is** `session_13_live`
    (confirmed ancestor), which is why the order below matches the reference's own.
  - `origin/session_14_live` @ `c5ab08b` — out of scope: competition pattern and
    sandboxed writes, which the brief excludes.
  - `origin/session_15..17_live` — later sessions, not read.
  - `estimator-web/` excluded from every git command and every conclusion.

---

## 1. What the brief settles — and what it does not

The brief grew a `# "Definition of Done" Criteria` section since the gap analysis.
That is the main delta and it adds two committed artifacts (§10). Everything else in
§1.1 answers a question the gap analysis left open.

### 1.1 Answered by the brief

| # (MISSING) | Question | Brief text | Resolution |
| --- | --- | --- | --- |
| D3 | `estimate_generator`'s tool | "`estimate_generator`: `calculate_estimate`." | **`calculate_estimate`** (`app/generation/agentic/agent_tools.py:274`). Not `derive_task_hours`. |
| D4 | Unit of the estimate | Tools return hours; the state sketch has `estimate: dict \| None`, no day field | **Hours.** No `HOURS_PER_DAY`, no conversion. |
| D5 | Thread namespacing | "the S13 checkpointer … enables pausing"; "no new infrastructure" | **A per-flow prefix.** S14 uses `s14:<id>`; the live flow uses `s13l:<id>`; the pre-work flow keeps the bare `estimation_id` it already writes. |
| D7 | Resume payload | "the human decision (approve / adjust / reject)" | **Typed at the HTTP boundary**; the stored dict stays free-form. |
| D8 | The Streamlit tab | "We also need to do a new streamlit tab for this section." | **A new tab** (seventh, §10). |
| D9 | Audit storage | "recorded using `structlog` … reconstructed from the logs" | **`structlog` + the state accumulator.** No table, no migration. |
| — | Graph granularity | The four agents are `requirements_extractor`, `budget_searcher`, `estimate_generator`, `coherence_validator` | S14 is **component-level** — the same granularity as our pre-work graph. It needs no classifier, structure, hours or analysis agent. |

### 1.2 Answered by you on 2026-12-06

| # | Answer | Effect on the plan |
| --- | --- | --- |
| Q1 | **Live parity first**, then A–C | §4, §6 and §11 reordered; S14 is written against the **post-live** state module |
| Q2 | **Gold replay for the human's decisions, not a mocked model** | New §5.3: record once, replay free; the mock is the *decision*, the model is real but recorded |
| Q3 | Commit `0.6`, engineer the fixtures to ground the happy path | C3 and the golden record both target that |
| Q4 | **A new tab for the live flow and a new contract for it** | §4.1: pre-work `/graph` and its fifth tab stay untouched; the live flow gets its own routes and a sixth tab |
| Q5 | Pooled checkpointer, recommended | It moves into Track L, where the reference put it — Track L ships first and pauses |

### 1.3 Answered on 2026-12-06 (all closed)

| # | Question | Answer |
| --- | --- | --- |
| Q6 | The live route prefix | **`/v1/estimate/graph/live/…`** — confirmed |
| Q7 | The recording run for the golden dataset | **Authorized** — one billed run, after the corpus ingest |
| Q8 | The pending corpus ingest | **Approved** — run it once, before the fixture work |
| Q9 | The happy-path fixture | **Engineered against the ingested corpus** so it does not pause at 0.6 |

---

## 2. What each session asks for, in this repo's terms

### 2.1 Track L — Session 13 live parity (the user-requested gap)

| Reference item | What it becomes here |
| --- | --- |
| `state.py` +71 (`merge_task_hours`, `structure`, `task_hours`, `gate*_decision`) | added to `app/domain/graph/state.py`; `budget_matches`/`errors`/`events` untouched |
| `agents/` 8 files (`classifier`, `structure`, `hours`, `analysis`, `proposal`, `gates`, `_common`, `__init__`) | `app/domain/graph/agents/`, prompts under `app/prompts/graph_agents/v1/` (Jinja, never Python strings) |
| `build.py` +135 (`Command` handovers, `Send` fan-out, two `interrupt` gates) | `build_graph(checkpointer)` rewired; the pre-work `nodes.py` stays, unwired, as the "before" |
| `estimate_graph.py` 361 changed (START / resume / state / stream / resume-stream / progress / proposal) | `app/routers/estimate_graph_live.py` at a new prefix (Q6), `GraphRunState` / `GraphProgress` in `app/domain/schemas/graph_estimation.py` |
| `activity.py` 209 + `get_graph_activity` | `app/domain/graph/activity.py`, Redis-with-in-process-fallback (the `runtime_config` pattern) |
| `personas.py` 53 + `GRAPH_PERSONAS_ENABLED` | same; cosmetic, ported because a test asserts every LLM node has one |
| `checkpointer.py` +36 (`AsyncConnectionPool`) | `open_checkpointer` gains the pool; `psycopg-pool` declared directly |
| `schemas.py` +75 (`ComplexityClassification`, `ReliabilityReport`, `CommercialProposal`) | added to `app/domain/graph/schemas.py` (graph-internal LLM I/O) |
| kit + runner + tests | `exercises/session-13/` extended; `scripts/run_graph_s13.py` gains the gate/decision flags; 5 new test files |

### 2.2 Tracks A–C — Session 14

| Brief item | What it becomes here |
| --- | --- |
| `SupervisorState` extending S13's state | `app/domain/graph/supervisor/state.py` — `SupervisorState(EstimationState, total=False)`, inheriting the **post-Track-L** module |
| ≥1 accumulator reducer for agent contributions | **Two**: `agent_contributions` (keyed on `step, agent, action, args_digest`) and `routing_history` (keyed on `step`); the six inherited reducers stay untouched |
| Manual `StateGraph` + `Command` supervisor | `supervisor/supervisor.py` — `supervisor(state) -> Command`; `create_supervisor` forbidden |
| Four specialised agents | `supervisor/agents.py`, each `state -> partial dict` |
| Least privilege, validated before execution | `supervisor/privilege.py` — `AGENT_PRIVILEGES`, `guarded_dispatch` wrapping the **existing** `agent_tools.dispatch_tool` (`:347`) |
| `structlog` audit | `agent_action` on allow, `agent_privilege_denied` on deny, `record_model_action` for tool-free calls |
| Trigger + `interrupt()` + `awaiting_human_review` | `supervisor/gate.py` + the typed routes below |
| Resume endpoint | `POST /v1/estimate/supervisor/{id}/resume`; 409 when nothing is pending |
| New Streamlit tab | `streamlit_supervisor_tab.py` + the seventh tab |
| Two committed traces | `exercises/session-14/` (§10) |

---

## 3. Conflicts found reading the brief against the repo

### 3.1 Hours, not engineer-days — resolved

The reference converts with `HOURS_PER_DAY = 8.0` and reads `total_engineer_days`.
Ours is `total_hours` (`app/domain/graph/schemas.py:73`), and `calculate_estimate`
returns `total_hours` (`agent_tools.py:274-307`). Nothing is converted;
`component_anchors` carry `estimated_hours`, and the gate's "adjust" path re-sums them.

### 3.2 `reasoning_effort` does not exist on our wrapper

`LLMWrapper.complete_structured` ends at `max_retries`
(`app/services/llm_wrapper.py:265-274`); the reference passes
`reasoning_effort=_reasoning_effort_for(model)` in **both** flows. Both ports drop
the argument and keep `_max_tokens_for` (`app/domain/graph/nodes.py:66`). Giving the
wrapper the parameter is a separate change to a module every flow uses.

### 3.3 The "two dispatchers" blocker narrows to nothing

`MISSING-session14.md` §0.3 assumed a merged dispatcher. With `calculate_estimate` as
the tool it is unnecessary: `dispatch_tool(name, raw_args, *, backend)`
(`agent_tools.py:347`) already routes `search_budgets`, `calculate_estimate` and
`validate_estimate`, and only `search_budgets` needs the backend. `guarded_dispatch`
therefore calls `await dispatch_tool(tool, args, backend=backend)` and nothing else.
`dispatch_recovery_tool`/`derive_task_hours` stay as they are and keep serving
Track L's hours-recovery agent.

**Largest scope reduction in this plan**: no tool-layer refactor, no signature
change, and the privilege tests can spy on the module-level `dispatch_tool`.

### 3.4 Our graph has no `Command`; Track L is a second graph

`app/domain/graph/build.py:71-87` wires static edges and two conditional exits to
`END`. Track L **rewires that same compiled graph** to the live topology (the
reference replaces the wiring, it does not add a graph), so `POST /graph` keeps its
pre-work contract only if we keep the old builder too.

**Resolution (Q4):** keep `build_graph` exactly as it is for `POST /graph` and the
fifth tab; add `build_live_graph` for the new contracts. Two builders, two routers,
two thread namespaces, one state module. That is the only combination where "the
contract remains unchanged" and "two `interrupt()` gates" are both true.

### 3.5 Prompts are Jinja, not module constants

The reference imports `_EXTRACT_SYSTEM_PROMPT` and friends out of `nodes.py`. Ours
are `app/prompts/graph/v1/*.j2` rendered by `render_graph_system_prompt`. Track L's
agents and Track A's supervisor both call the renderer, so one template change serves
both, and the "never f-string a prompt" rule holds.

### 3.6 `out_of_range` is coupled to an English substring

`_validate` (`nodes.py:223-261`) reports range violations with `"… is outside the
plausible range […]h implied by its references."` Both ports derive `out_of_range`
by substring. Keep it, and pin the phrase with a test rather than changing the return
type of a mutation-tested module.

### 3.7 The checkpointer is unpooled, and Track L now ships first

`open_checkpointer` holds one connection for the app's lifetime
(`checkpointer.py:58`). Track L's two gates can sit for hours. The pool is the
reference's `session_13_live` change, so it lands there (phase L4) with
`psycopg-pool` declared directly — not left to a later session.

### 3.8 S14 must be written against the post-Track-L state

Because Track L ships first, `EstimationState` will gain `structure`,
`approved_modules`, `task_hours`, `analysis_report`, `gate1_decision`,
`gate2_decision` and `proposal` before `SupervisorState` subclasses it. The S14
agents still read `components`/`budget_matches`, which remain. Two consequences:
tests must not assert a field count, and the S14 review must re-read the state module
rather than the version in this plan.

### 3.9 The task corpus prerequisite is still pending from Session 13

Track L's deliverable run needs `historical_task` chunks (`build_task_corpus.py
--ingest`, billed, still pending per the 2026-11-30 handoff). Without it the fan-out
finds no analogs and every run pauses — which is also why Q3's "engineer the happy
path to ground" has to be verified against an ingested corpus, not a stub.

---

## 4. What this plan builds

### 4.1 Track L — Session 13 live parity (first)

| # | Artefact | Adaptation |
| --- | --- | --- |
| L1 | `app/domain/graph/state.py` | `merge_task_hours` (keyed reducer), plus `complexity`, `reformulated_transcript`, `structure`, `approved_modules`, `gate1_decision`, `task_hours`, `analysis_report`, `gate2_decision`, `proposal` |
| L2 | `app/domain/graph/agents/` (8 modules) + `app/prompts/graph_agents/v1/` | classifier, structure, hours (fan-out branch + join), analysis, proposal, gates, `_common` (`modules_from_structure`, `flag_reason`, `recompute_estimate_totals`, `build_estimate`) |
| L3 | `app/domain/graph/build.py` + `build_live_graph` | `START → classifier → (Command) structure → gate1 → Send × N → join → (Command) analysis → gate2 → proposal \| END` |
| L4 | `app/domain/graph/checkpointer.py` | `AsyncConnectionPool` (min 1, max 10, `autocommit`, `prepare_threshold=0`, `dict_row`); `psycopg-pool` declared |
| L5 | `app/domain/graph/activity.py` + `get_graph_activity` | `describe_node` emitting our `NodeEvent` shape; Redis list or process dict |
| L6 | `app/routers/estimate_graph_live.py`, `app/domain/schemas/graph_estimation.py` | START / resume / state / stream / resume-stream / progress / proposal at the new prefix; `GraphRunState`, `GraphProgress`, `PendingGate`, `ActivityEntry`, `GraphProposalResponse` |
| L7 | `app/domain/graph/personas.py` | `GRAPH_PERSONAS_ENABLED`, `persona_for` |
| L8 | `scripts/run_graph_s13.py` (extended), `exercises/session-13/` (extended), `streamlit_live_graph_tab.py` | gate/decision flags; the demo transcript; **the sixth tab** |

Route surface at the new prefix (Q6 names it; the shape is fixed):

| Verb | Purpose |
| --- | --- |
| `POST /v1/estimate/graph/live` | START → runs to gate 1; `state="paused"` |
| `POST /v1/estimate/graph/live/{id}/resume` | `Command(resume=decision)`; 409 when nothing is pending |
| `GET  /v1/estimate/graph/live/{id}/state` | snapshot; 404 unknown |
| `POST /v1/estimate/graph/live/stream` | 202, background `astream`, `state="running"` |
| `POST /v1/estimate/graph/live/{id}/resume-stream` | 202, background resume |
| `GET  /v1/estimate/graph/live/{id}/progress` | current state + activity feed |
| `POST /v1/estimate/graph/live/{id}/proposal` | stateless proposal over the validated estimate; 409 if none |

### 4.2 Track A — S14 Level 1

| # | Artefact | Adaptation |
| --- | --- | --- |
| A1 | `supervisor/state.py` | `SupervisorState(EstimationState)`, `AgentContribution`, `RoutingRecord`, `_keyed_append`, `append_contributions`, `append_routing`, `privilege_violations` |
| A2 | `supervisor/privilege.py` | table from the brief, `PrivilegeViolation`, `assert_allowed`, `_digest`, `_preview`, `record_model_action`, `guarded_dispatch` → `agent_tools.dispatch_tool` |
| A3 | `supervisor/agents.py` | four pure bodies reusing `render_graph_system_prompt`, `make_retrieval_backend`, `_norm`, `_references_for`, `_validate`, `_max_tokens_for` |
| A4 | `supervisor/supervisor.py` + `build.py` | `Command` router (step budget, legality, fallback, digest); the star with `destinations=` |
| A5 | `app/main.py` | `app.state.supervisor_graph`, built after the checkpointer, in its own `try` |

### 4.3 Track B — S14 Level 2

| # | Artefact | Adaptation |
| --- | --- | --- |
| B1 | `supervisor/gate.py` | `review_reasons` (pure), `_apply_decision`, `human_review_gate` (`interrupt()` first) |
| B2 | `app/domain/schemas/supervisor_estimation.py` | request / resume / `PendingHumanReview` / `SupervisorRunState` |
| B3 | `app/routers/estimate_supervisor.py` | START / resume / state at `/v1/estimate/supervisor`, `s14:` prefix |

### 4.4 Track C — UI, runner, golden dataset, artifacts, docs

| # | Artefact | Adaptation |
| --- | --- | --- |
| C1 | `scripts/run_supervisor_s14.py` | `--memory --stub --record --replay --decision --violate --out` |
| C2 | `supervisor/replay.py` | `ReplayWrapper` + `load_golden`/`record_golden` — the record/replay seam (§5.3) |
| C3 | `streamlit_supervisor_tab.py` + **seventh tab** | pure helpers + `render_supervisor_tab`; pause card, three buttons, audit table, trace export |
| C4 | `exercises/session-14/` | two transcripts, `golden_supervisor_run.json`, the two traces, README (§10) |
| C5 | `supervisor/report.py` | pure renderer; `artifacts.py` stays untouched |

---

## 5. Decisions

### 5.1 Settled (do not re-open)

| # | Decision | Answer |
| --- | --- | --- |
| D1 | `estimate_generator`'s tool | `calculate_estimate` |
| D2 | Unit | hours, no conversion |
| D3 | Audit storage | `structlog` + state accumulator; no table |
| D4 | Resume payload | typed `approve \| adjust \| reject` at the route |
| D5 | Thread namespaces | `s14:<id>` (S14), `s13l:<id>` (live), bare id (pre-work) |
| D6 | The tab | a sixth tab for the live flow, a seventh for S14 |
| D7 | Graph construction | hand-built `StateGraph` + `Command`; `create_supervisor` forbidden |
| D8 | The four agents and their privileges | exactly the brief's table |
| Q1 | Order | **Track L first, then A–C** |
| Q3 | Threshold | **`0.6` committed**, fixtures engineered to ground the happy path, calibrated against the first real run |
| Q4 | `/graph` contract | **pre-work route untouched; new routes + new tab for the live flow** |
| Q5 | Pooled checkpointer | **in Track L (phase L4)** |

### 5.2 Open

| # | Decision | Options | Recommendation | Impact if deferred |
| --- | --- | --- | --- | --- |
| Q6 | Live route prefix | **`/v1/estimate/graph/live/…`** (confirmed 2026-12-06) | — |
| Q7 | The recording run | **Authorized** (2026-12-06): one billed run creates `golden_supervisor_run.json` | — |
| Q8 | Corpus ingest | **Approved** (2026-12-06): `build_task_corpus.py --ingest` runs before the fixture work | — |
| Q9 | Happy-path fixture | **Engineered against the ingested corpus** so it trips no trigger at `0.6` | If it cannot be made to ground, the contrast is documented as "one trigger vs three" — decided at recording time, not assumed |

### 5.3 Q2 in detail — the golden dataset is the *human*, not the model

You asked whether a golden dataset can mock the human instead of the model. Yes, and
it is the better design — but it changes what gets recorded and what it proves.

- **What is recorded:** the *model's* real structured answers, once, into
  `exercises/session-14/golden_supervisor_run.json`, keyed by
  `(node, call_index, sha256(prompt))`. The **human's** decisions are authored by
  hand in the same file (`approve` / `adjust` / `reject` plus overrides).
- **What is replayed:** both, through one seam. `ReplayWrapper.complete_structured`
  returns the recorded payload for the prompt hash; the gate receives the authored
  decision instead of calling `interrupt()` (a `hitl` strategy on the runner and on
  the test harness). The graph, the reducers, the privilege checks, the audit rows
  and the routing loop are all the real ones.
- **What it proves:** the pause, the resume, the idempotent accumulators, the audit
  trail, and that the recorded run reaches the same `status` on every replay —
  deterministically, with no key and no database.
- **What it does not prove:** that the router picks well on a *new* transcript, and
  that `0.6` is calibrated. Those need the real run (Q7) and are what §10's
  `example_run_edge_case.txt` shows.
- **The cost story:** one billed recording run, then unlimited free replays — the
  same economics as `evals/golden_generation_s11.json`, and the reason a "golden
  dataset" (your word) beats a scripted fake: the fixture is real model output, not
  our guess at it.
- **The drift rule:** the file records the prompt hash. Change a prompt, a threshold
  or a model and the replay misses loudly (`GoldenMissError`) instead of returning a
  stale answer — the same posture as gotcha 8's cache keys.

---

## 6. Phases

Each phase ends with `uv run pytest -q` and `uv run pytest -q tests/test_docs_links.py`
green. TDD ordering is §7: the red tests for a phase are written first.

### Group L — Session 13 live parity (ships first)

**L0 — Specs, config, dependency (0.5 day).**
- `specs/029-session-13-live-graph.md` (030 is reserved for S14, §A0).
- `app/config.py` after `:170`: `GRAPH_CLASSIFIER_MODEL`, `GRAPH_ANALYSIS_MODEL`,
  `GRAPH_PROPOSAL_MODEL`, `GRAPH_PROPOSAL_ENABLED`, `GRAPH_PERSONAS_ENABLED`,
  `GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY`. `.env.example` the same.
- `pyproject.toml`: `psycopg-pool` direct.
- **Verify:** `tests/test_docs_links.py`; `tests/test_config.py`.

**L1 — State and the keyed reducer (0.5 day).**
- `merge_task_hours`, the nine new fields.
- **Verify:** `tests/test_graph_state_live.py` — keyed dedupe by `(module, task)`,
  a re-emitted row replaces rather than appends, the three pre-work reducers still
  carry `operator.add`.

**L2 — The agent package (2 days).**
- Eight modules plus the Jinja templates; `_common` helpers with hand-computed tests.
- **Verify:** `tests/test_graph_agents.py` — classifier returns complexity + brief;
  structure proposes no hours; `estimate_task_hours` returns a one-element list;
  `recompute_estimate_totals` grid (all / mixed / none grounded);
  `build_estimate` grafts by `(module, task)`.

**L3 — Build, fan-out and the two gates (1.5 days).**
- `build_live_graph`; `fan_out_hours`; `human_gate_structure` and
  `human_gate_analysis` (`interrupt()` first); `route_after_gate2`.
- **Verify:** `tests/test_graph_live_flow.py` — one `Send` per task, none → join,
  the flow pauses at both gates and completes, gate-2 overrides recompute totals,
  a resume does not duplicate `task_hours`.

**L4 — Pooled checkpointer (0.5 day).**
- `AsyncConnectionPool`; fallback path unchanged.
- **Verify:** `tests/test_graph_checkpointer.py` extended — pool opens/closes, the
  labelled `MemorySaver` fallback survives, `saver_conninfo` still strips both
  driver tokens.

**L5 — Routes, activity, personas (2 days).**
- The seven routes at the new prefix; `GraphRunState`/`GraphProgress`; `activity.py`
  with `describe_node`; `personas.py`.
- **Verify:** `tests/test_estimate_graph_live_route.py` (422/404/409/503/502, paused
  vs completed, unknown id), `tests/test_graph_activity.py` (one line per node,
  never raises on an unknown shape), `tests/test_graph_personas.py`.

**L6 — Live tab, runner, kit (1.5 days).**
- `streamlit_live_graph_tab.py` + the sixth tab; `run_graph_s13.py` gains
  `--decision/--gate/--stream`; the extended kit.
- **Verify:** `tests/test_streamlit_live_graph_tab.py` (helpers import without
  Streamlit; no `st.` at import); a `--memory --stub` run.

**L7 — Docs, closeout, mutation (1 day).**
- AGENTS.md (Layout, flow table, Endpoints, gotchas), `docs/data-flows.md`,
  `docs/architecture.md:84`, `specs/README.md`, the tab count ("six tabs").
- `[tool.mutmut]` + `scripts/mutation_s14.ps1` covering `agents/_common.py`,
  `build.py` (`fan_out_hours`, `route_after_gate2`) and `activity.describe_node`.
- **Verify:** full suite; docs links; `uv lock --check`; the container mutation run.

### Group A — S14 Level 1

**A0 — Spec 030, config (0.25 day).**
- `specs/030-session-14-supervisor.md`; six `SUPERVISOR_*` fields after the L0 block.
- **Verify:** `tests/test_config.py`, `tests/test_docs_links.py`.

**A1 — State and routing decision (0.5 day).**
- **Verify:** `tests/test_supervisor_state.py` — inheritance from the **live** state,
  keyed idempotency, `supervisor_steps` has no reducer, distinct `args_digest` keeps
  repeated tool calls apart.

**A2 — Privilege and audit (1 day).**
- **Verify:** `tests/test_supervisor_privilege.py` — table shape, ≤1 tool per agent,
  a denial never reaches `dispatch_tool` (module-level spy), strict mode raises, same
  args → same digest, a throwing tool becomes an `error` row.

**A3 — The four agents (1.5 days).**
- **Verify:** `tests/test_supervisor_agents.py` — each body returns only its keys;
  anchors carry `estimated_hours`/`unbudgeted`; `confidence = base × ratio − 0.1 ×
  issues`, clamped.

**A4 — Router, build, lifespan (1.25 days).**
- **Verify:** `tests/test_supervisor_routing.py` — ladder, legality, empty search
  does not loop, illegal choice overridden, outage falls back, step budget finishes;
  `tests/test_supervisor_build.py` — compiled node set equals the declared topology.

### Group B — S14 Level 2

**B1 — Gate (1 day).** One test per trigger; approve keeps the estimate, reject
keeps it with `status="rejected"`, adjust re-derives `total_hours`.

**B2 — Contract and three verbs (1 day).** 200 completed, 200 paused with
`awaiting_human_review`, 422 / 404 / 409 / 503 / 502.

### Group C — S14 UI, golden dataset, artifacts

**C1 — Runner (0.5 day).** `--help`; `--memory --stub --replay` runs without a key;
`--violate` prints `[DENIED]` and logs `agent_privilege_denied`.

**C2 — Replay seam and the golden file (0.75 day).** `tests/test_supervisor_replay.py`
— a recorded payload replays verbatim, a changed prompt raises `GoldenMissError`, a
recorded decision is fed to the gate without calling `interrupt()`.

**C3 — Streamlit tab (1 day).** Helpers import without Streamlit; the pause card
renders every reason; the three buttons post the typed payload; 409 is described in
prose.

**C4 — Kit and the two traces (0.75 day).** `example_run_edge_case.txt` (real,
billed) and `automated-mocked-test-{YYYYMMDD}.txt` (replay, free).

**C5 — Docs, closeout, mutation (0.75 day).** Seven-tab count, the new endpoint
table, `specs/030`; mutation targets `privilege`/`supervisor`/`gate`.

**Estimate:** Track L 8.5–10 days · A–C 10.5–11.5 days = **19–21.5 working days**,
plus three billed operations (corpus ingest, the S13 live run, the S14 golden record)
and no billed step for any replay.

---

## 7. TDD protocol and the test strategy

The operating model is the one the last three sessions used: architect holds the
contract, QA writes the red suite, backend makes it green, ownership is disjoint.

### 7.1 The protocol

1. **Red first, per phase.** The failure must be an assertion, not an `ImportError`.
2. **Backend may not weaken, skip or rewrite a QA test.** A wrong contract escalates.
3. **One behavioural assertion per test**, except where the sequence is the contract.
4. **Hermetic always** — no network, no `.env`, no Redis, no Postgres in `tests/`.
5. **Async tests use `asyncio.run`** — no `pytest-asyncio` here
   (`tests/test_graph_nodes.py:84` is the pattern).
6. **Only the runner writes into `exercises/`.** No test writes to a committed folder.

### 7.2 Owner map

| Owner | Files |
| --- | --- |
| QA-L1 | `tests/test_graph_state_live.py`, `tests/test_graph_agents.py` |
| QA-L2 | `tests/test_graph_live_flow.py`, `tests/test_graph_activity.py`, `tests/test_graph_personas.py` |
| QA-L3 | `tests/test_estimate_graph_live_route.py`, `tests/test_streamlit_live_graph_tab.py` |
| QA-A | `tests/test_supervisor_state.py`, `tests/test_supervisor_privilege.py` |
| QA-B | `tests/test_supervisor_routing.py`, `tests/test_supervisor_build.py`, `tests/test_supervisor_agents.py` |
| QA-C | `tests/test_supervisor_gate.py`, `tests/test_estimate_supervisor_route.py` |
| QA-D | `tests/test_supervisor_replay.py`, `tests/test_streamlit_supervisor_tab.py`, `tests/test_supervisor_security.py`, `tests/test_supervisor_performance.py`, `tests/test_supervisor_maintainability.py` |
| BE-L | `app/domain/graph/{state,build,checkpointer,activity,personas}.py`, `app/domain/graph/agents/*`, `app/prompts/graph_agents/v1/*` |
| BE-L2 | `app/routers/estimate_graph_live.py`, `app/domain/schemas/graph_estimation.py`, `scripts/run_graph_s13.py`, `streamlit_live_graph_tab.py` |
| BE-A | `app/domain/graph/supervisor/{__init__,state,privilege,agents,supervisor,build,replay}.py` |
| BE-B | `app/domain/graph/supervisor/{gate,report}.py`, `app/domain/schemas/supervisor_estimation.py`, `app/routers/estimate_supervisor.py`, `app/main.py` |
| BE-C | `scripts/run_supervisor_s14.py`, `streamlit_supervisor_tab.py`, `streamlit_app_loader.py`, `exercises/session-14/*` |
| Architect | `specs/030` (S14), `specs/029` (Track L), `pyproject.toml`, `app/config.py`, `.env.example`, `docs/*`, `AGENTS.md`, `README.md`, reports, closeout |

### 7.3 The categories

| Category | Files | Proves |
| --- | --- | --- |
| **Unit** | `test_graph_state_live.py`, `test_supervisor_state.py`, `test_supervisor_build.py`, `test_supervisor_gate.py` | reducers, topology, the triggers as pure functions |
| **Decision table** | `test_graph_agents.py` (`recompute_estimate_totals`), `test_supervisor_routing.py` (state × target), `test_supervisor_gate.py` (trigger matrix), `test_supervisor_agents.py` (`_confidence_score`) | each rule set is total and ordered |
| **Integration** | `test_estimate_graph_live_route.py`, `test_estimate_supervisor_route.py`, `test_supervisor_replay.py` | HTTP bodies and statuses, pause → resume over a real `MemorySaver`, replay fidelity |
| **Performance** | `test_graph_live_performance.py`, `test_supervisor_performance.py` | one router call per step, ≤ `SUPERVISOR_MAX_STEPS`, one retrieval per component, one gpt-5 recovery loop per batch, no tool call from the extractor |
| **Security** | `test_supervisor_security.py` | bounds, no exception text or key in a body, hostile chunk text cannot flip `status` or forge a routing row |
| **Maintainability** | `test_supervisor_maintainability.py`, `test_graph_maintainability.py` | no `create_supervisor`, prompts from Jinja, `AGENT_PRIVILEGES` equals the brief, `dispatch_tool` imported at module level, the pre-work builder still compiles the old topology |
| **Gray box** | `test_graph_agents.py`, `test_supervisor_agents.py`, `test_streamlit_*_tab.py` | the exact `complete_structured` kwargs, the partial-update shapes, the rendered cards |
| **Mutation** | `scripts/mutation_s14.ps1` | `_is_legal`, `_fallback_next`, `review_reasons`, `_confidence_score`, `_apply_decision`, `fan_out_hours`, `recompute_estimate_totals` |

### 7.4 The three regressions to port first

- `test_an_empty_search_result_does_not_loop_the_router` — "already acted" reads
  `routing_history`, not whether `budget_matches` is non-empty.
- `test_repeated_tool_calls_in_one_step_are_kept_apart` — the contribution key
  includes `args_digest`.
- `test_resume_does_not_duplicate_the_fan_out` (Track L's own) — `merge_task_hours`
  is keyed, so re-entering a `Send` branch replaces.

---

## 8. Deliberate differences — do not converge

| # | Ours | Reference | Why |
| --- | --- | --- | --- |
| 1 | Hours | engineer-days, `HOURS_PER_DAY = 8` | Product contract; MISSING-session13 D9 |
| 2 | No auth, no rate limiting | `require_estimate_key`, limiter | One process, no tenancy (AGENTS.md) |
| 3 | Prompts in `app/prompts/**/*.j2` | prompt constants in the modules | Repo rule: never f-string a prompt |
| 4 | `NodeEvent` trace shape | plain dicts | `state.py:52-57` already feeds the bundle and the tabs |
| 5 | `calculate_estimate` (median × 1.15) for S14 | `derive_task_hours` alias | The brief names the S12 tool; ours exists |
| 6 | `derive_task_hours` stays for Track L's recovery agent | one tool for both | Track L's fan-out needs consensus; S14 needs a component median. Two tools, two granularities, both ours |
| 7 | Two graph builders, two contracts, two tabs | one of each | Q4: the pre-work contract must not move |
| 8 | `supervisor/report.py` separate | prints from the runner | `artifacts.py` is mutation-tested; leave it alone |
| 9 | `MemorySaver` fallback labelled `checkpointer` | Postgres only | Gotcha 99; a laptop run must not 503 |
| 10 | Golden replay is ours (no reference counterpart) | real calls only | Deterministic artifact without a key (§5.3) |

---

## 9. The brief's Definition of Done → evidence

| Brief bullet | Proven by | Artefact |
| --- | --- | --- |
| Execute end to end without failures | `test_supervisor_replay.py` + the replay run | `automated-mocked-test-{date}.txt` |
| Levels 1–3 complete | §6 phases, one test file each | — |
| The new module's suite running and updated | §7.3; the suite count in the closeout | — |
| Manual `StateGraph` + `Command`, routing in the trace | `test_supervisor_routing.py`, `test_supervisor_build.py`, `test_supervisor_maintainability.py` | `routing_history` in the trace |
| Least privilege; the extractor has no tools | `test_supervisor_privilege.py`, `test_supervisor_agents.py` | `agent_contributions` rows |
| Typed state extending S13 + an accumulator | `test_supervisor_state.py` | — |
| Graph runs; estimate + status; contract unchanged | `test_estimate_supervisor_route.py` | `SupervisorRunState` |
| Pause on confidence, persisted, `awaiting_human_review` | `test_supervisor_gate.py`, route test, the restart check | `example_run_edge_case.txt` |
| Resume continues from the checkpoint | `test_supervisor_replay.py`, route test | `example_run_edge_case.txt` |
| A complete pause+resume trace in `exercises/session-14` | the CLI run with `--decision approve` | `example_run_edge_case.txt` |
| An automated e2e with the human mocked | the replay run | `automated-mocked-test-{date}.txt` |

Track L's own DoD (the user's request): the live flow pauses at both gates, resumes,
writes an activity feed the tab can poll, and keeps `POST /graph` byte-compatible —
`tests/test_estimate_graph_route.py` still green, unchanged.

---

## 10. The artifact contracts

### 10.1 `exercises/session-14/`

```
exercises/session-14/
  README.md                          the exercise in our words + how to run
  sample_transcript_edge_case.txt    trips one trigger, deliberately
  sample_transcript_happy_path.txt   grounded, in range, ships
  golden_supervisor_run.json         recorded model answers + authored decisions
  example_run_edge_case.txt          the committed pause -> resume trace (real)
  automated-mocked-test-20261206.txt the committed replay e2e (human mocked)
  runs/                              optional bundle per run (gitignored)
```

Rules:

- **Two transcripts, written here.** The reference's are Spanish; ours are English
  fixtures, and the e2e pins that the edge case trips exactly one trigger while the
  happy path trips none — the reference's own README admits its stub corpus makes
  **both** pause, which is not a contrast.
- **`golden_supervisor_run.json` is a fixture, not an eval golden set.** It is not
  `evals/golden_dataset.json`; it lives with the exercise because it exists to make
  *this* trace reproducible.
- **The replay is hermetic.** No key, no Postgres, no corpus. The date in the file
  name comes from the run's `meta`, not from `datetime.now()`.
- **No secrets, no prompt text, no full transcript** in any artifact.

### 10.2 `exercises/session-13/` (extended by Track L)

Add `demo_ciclo_completo.txt` (the live demo transcript) and
`demo_ciclo_completo_run.txt` (its committed trace). The existing pre-work bundle
layout (`logs.txt`, `run_state.json`, `trace.jsonl`, `graph.mmd`, `graph.dot`,
`run_report.md`, `checkpoint.txt`) stays as is; the live run adds `activity.jsonl`
and the gate decisions to `checkpoint.txt`.

### 10.3 The commands

```powershell
# L: corpus once (billed, idempotent) — the prerequisite for any grounded run
docker compose exec api uv run python scripts/build_task_corpus.py --ingest

# L: the live demo trace (billed)
docker compose exec api uv run python scripts/run_graph_s13.py `
    --transcript exercises/session-13/demo_ciclo_completo.txt --decision approve `
    --out exercises/session-13/demo_ciclo_completo_run.txt

# C: record the S14 golden dataset once (billed, Q7)
docker compose exec api uv run python scripts/run_supervisor_s14.py `
    --record --transcript exercises/session-14/sample_transcript_edge_case.txt

# C: replay it, free and deterministic
uv run python scripts/run_supervisor_s14.py --memory --stub --replay `
    --transcript exercises/session-14/sample_transcript_edge_case.txt `
    --out exercises/session-14/automated-mocked-test-20261206.txt

# C: a denial in the trail
uv run python scripts/run_supervisor_s14.py --memory --stub --replay --violate

# C: the real pause-then-resume trace (billed)
docker compose exec api uv run python scripts/run_supervisor_s14.py `
    --transcript exercises/session-14/sample_transcript_edge_case.txt --decision approve `
    --out exercises/session-14/example_run_edge_case.txt
```

---

## 11. Risks

1. **Track L ships first, so S14 is written against a moving `EstimationState`.**
   A1 inherits nine fields it did not see at plan time. Mitigation: the S14 state
   review re-reads `app/domain/graph/state.py` after L1, and no test asserts a field
   count.
2. **The corpus ingest is a hard prerequisite for both deliverable traces.** It is
   still pending from Session 13. Without it, every run pauses and `budget_matches`
   is zero — which would silently make Track L's fan-out look "working" while
   estimating nothing.
3. **Golden drift.** A prompt, model or threshold edit invalidates the recorded
   answers. The hash key makes it fail loudly, but the fixture must then be
   re-recorded (billed). Keep prompts frozen between C4 and the final run.
4. **Golden replay can become theatre.** It proves the plumbing, never the routing
   judgement. `example_run_edge_case.txt` exists to cover what replay cannot.
5. **Threshold 0.6 without calibration.** The reference's own arithmetic
   (`medium 0.6 × ratio − 0.1 × issues`) lands under 0.6 whenever grounding is
   imperfect. Q3 commits the number; the first real run decides whether the committed
   trace needs regenerating.
6. **Two contracts, two tabs, one loader.** Seven tabs is crowded, and the loader
   must not import either tab at module scope (gotcha 100's structural check does not
   cover new files automatically — extend it).
7. **`interrupt()` is new to this repo.** The checkpoint payload must survive
   Pydantic → dict → JSON; Track L's `task_hours` rows start as models. Assert the
   round trip, do not assume it.
8. **Dependency surface.** Track L declares `psycopg-pool`; adding it may re-resolve
   `langgraph-checkpoint-postgres`. Read the lock diff, rebuild the image, re-run the
   suite in-container.
9. **Mutation gate needs Linux.** `mutmut` targets seven pure functions now; the
   container run is a separate step and is easy to defer twice.
10. **Brief drift.** It grew 1,286 characters during the previous turn. If the DoD
    changes again, §10 reopens.

---

## 12. What I need from you

**Answered 2026-12-06:** Q1 (live first), Q2 (golden replay for the human), Q3
(0.6, fixtures engineered, calibrate later), Q4 (new tab + new contract for the
live flow), Q5 (pooled checkpointer in Track L).

1. **Q6 — the live route prefix.** `/v1/estimate/graph/live/…` (my default) or
   something else? One line.
2. **Q7 — the recording run.** Authorize the single billed run that creates
   `golden_supervisor_run.json`, or ship the scripted fallback first and record later?
3. **Corpus ingest.** It is still pending from Session 13 and both deliverable traces
   need it. Approve it once now, or should Track L stop at the hermetic suite and
   leave both traces to a later session?
4. **Threshold fixture.** For `sample_transcript_happy_path.txt` to *not* pause at
   0.6, it must ground nearly every component. Do you want it engineered against the
   ingested corpus at recording time (recommended), or accept that it may pause and
   document the contrast as "one trigger vs three"?

Once these are answered the plan is approved and I start with L0 (spec 029, config,
`psycopg-pool`) and the red tests for L1.

---

## 13. Non-goals

- `estimator-web/` — ignored; not evidence for anything.
- Competition pattern and sandboxed writes (`session_14_live`).
- `session_15/16/17_live`.
- Auth, API keys, rate limiting.
- A database table for the audit trail, a Redis run store, any migration.
- New retrieval, new corpus, new chunk types — both flows ground on the existing
  `historical_task` corpus.
- Rewriting the pre-work `nodes.py`, prompts or artifacts — they stay as the "before".
- Moving `POST /graph` or its fifth tab.

---

## Appendix A — reference inventory

| Freeze | Delta | What it gives |
| --- | --- | --- |
| `session_13_live` @ `c20b171` | 29 files, +3458 / −299 | `activity.py` 209, `agents/` 8 files (51/113/68/60/154/94/87/91), `personas.py` 53, `build.py` +135, `checkpointer.py` +36, `state.py` +71, `schemas.py` +75, `graph_estimation.py` +96, `dependencies.py` +11, `config.py` +25, router 361 changed, runner 174 changed, kit 3 files, tests 5 files (`test_activity.py` +68, `test_estimate_recompute.py` +64, `test_personas_proposal.py` +67, `test_graph.py` 359 changed, `test_state.py` +36) |
| `session_14` @ `d5830a0` | 27 files, +3758 / −5 | `supervisor/{state,privilege,agents,supervisor,gate,build,__init__}.py` (181/233/422/251/170/86/50), `schemas.py` +39, `supervisor_estimation.py` 86, `estimate_supervisor.py` 197, `config.py` +23, `.env.example` +25, `main.py` +35/−5, runner 328, kit 4 files, tests 1,048 (+150 conftest) |
| `session_14_live` @ `c5ab08b` | 24 files, +2023 / −10 | out of scope: `competition.py` 238, `sandbox.py` 336, three failure-mode demos |

**S14 test files:** `test_gate.py` 134, `test_privilege.py` 167,
`test_supervisor_graph.py` 245, `test_supervisor_routing.py` 179,
`test_supervisor_state.py` 121, `test_estimate_supervisor.py` 202, `conftest.py` 150.

## Appendix B — the edits outside the two new packages

- `app/config.py`: the six `GRAPH_*` live fields after `:170` (L0), then the six
  `SUPERVISOR_*` fields (A0).
- `.env.example`: the same twelve keys after `:146`.
- `app/main.py`: `app.state.live_graph` (L) and `app.state.supervisor_graph` (A5),
  each in its own `try`; mount two routers at `:115`.
- `app/domain/graph/schemas.py`: Track L's four models, then `SupervisorTarget` /
  `SupervisorDecision`.
- `app/domain/schemas/graph_estimation.py`: Track L's run-state contract, beside the
  untouched pre-work request/response.
- `pyproject.toml`: `psycopg-pool`; the extended `[tool.mutmut]` scope.
- `streamlit_app_loader.py:166`: a sixth and then a seventh tab.
- Docs: `AGENTS.md`, `docs/data-flows.md`, `docs/architecture.md:84`,
  `docs/README.md`, `README.md`, `specs/README.md`.
- New: `specs/029-session-13-live-graph.md`, `specs/030-session-14-supervisor.md`.
