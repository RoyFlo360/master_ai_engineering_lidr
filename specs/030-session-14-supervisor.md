# 030 — The Session-14 supervisor: model-owned routing, least privilege, human-in-the-loop

- **Status:** Implemented (both committed traces produced, 2026-12-07)
- **Date:** 2026-12-06
- **Scope:** `app/domain/graph/supervisor/` (new package: `state`, `privilege`, `agents`,
  `supervisor`, `gate`, `build`, `contract`), `app/domain/schemas/supervisor_estimation.py`
  (new), `app/routers/estimate_supervisor.py` (new), `app/main.py` (third graph +
  router), `app/config.py` (six `SUPERVISOR_*` keys), `app/domain/graph/schemas.py`
  (`SupervisorTarget`, `SupervisorDecision`), `app/generation/rag/agent_retrieval.py`
  (`make_args_backend`), `streamlit_supervisor_tab.py` (new), `streamlit_app_loader.py`
  (seventh tab), `scripts/run_supervisor_s14.py` (new), `exercises/session-14/` (new kit)
- **Supersedes / Superseded by:** builds on spec 029; does not replace it

## Problem

Spec 029 shipped the estimation flow as a multi-agent pipeline, but the ORDER of its
agents was written in `build.py` at authoring time. The Session-14 brief asks for the
line that separates a workflow from an agentic system: **who owns the control flow**. The
model must decide which specialist acts next, each agent must be limited to the tools it
needs, and a human must be able to intervene when the estimate is not trustworthy.

Two constraints shape the design:

1. The contract toward the caller does not change — transcript in, estimate plus `status`
   out. The only new fact is that a run may pause.
2. The existing pre-work and live graphs must keep working untouched.

## Goals

- **Level 1.** A manually built `StateGraph` + `Command` supervisor (never
  `create_supervisor`) routing at runtime to four pure agents; a `SupervisorState`
  inherited from the live state with two keyed accumulators.
- **Level 2.** Three deterministic trigger conditions, `interrupt()` on the shared
  checkpointer, `status = "awaiting_human_review"`, and a resume verb taking
  approve / adjust / reject.
- **Level 3.** A declarative privilege table enforced BEFORE execution, plus a
  `structlog` trail that reconstructs a run — denials included.

## Non-goals

- The competition pattern and sandboxed writes (a later session's material).
- Rewiring the pre-work or live graphs, or their tabs.
- Auth, API keys, rate limiting (repository posture).
- A database table for the audit trail; the state + logs are the trail.
- A billed deliverable run: the code ships; the trace is a separate authorization.

## Design

The supervisor is a **third** compiled graph beside the pre-work and live ones, over the
same `EstimationState` and the same checkpointer. Its router namespaces thread ids as
`s14:<id>`, so a supervisor state can never be resumed into another flow's topology.

The router is LLM-driven but caged by three deterministic brakes — a step budget, a
legality guard and a fallback ladder. The legality guard reads "already acted" from
`routing_history`, not from whether an output channel is populated: a budget search that
legitimately finds nothing must not be re-routed forever.

`coherence_validator` writes FACTS (`confidence`, `out_of_range`,
`grounded_components`); `gate.review_reasons` owns the VERDICT. That split is what lets
the threshold move by configuration without touching the validator.

Two accumulators are KEYED rather than `operator.add`, because `interrupt()` re-executes
the gate on resume: `agent_contributions` keyed on
`(step, agent, action, args_digest)` and `routing_history` keyed on `step`. The digest is
in the key because one agent legitimately calls one tool once per component inside one
step — keying without it would make the second call replace the first.

## Contract

```
POST /v1/estimate/supervisor
{"transcript": "<100..50000 chars>", "estimation_id": "<optional, <=128>"}
→ 200 SupervisorRunState {estimation_id, state: "paused"|"completed", status,
        pending_review, estimate, confidence, requirements, components,
        budget_matches, validation, human_decision, routing_history,
        agent_contributions, privilege_violations, errors}

POST /v1/estimate/supervisor/{estimation_id}/resume
{"decision": "approve"|"adjust"|"reject", "estimate_overrides": {...}, "note": "..."}
→ 200 SupervisorRunState; 409 when nothing is pending

GET  /v1/estimate/supervisor/{estimation_id}/state
→ 200 SupervisorRunState; 404 unknown
```

`status` reads `awaiting_human_review` while paused — derived by
`contract.build_run_state`, never stored, because the run is genuinely mid-node. 422 on a
bad field or an unknown decision; 503 when `app.state.supervisor_graph is None`; 502 on a
node/LLM failure with a generic body.

## Verification

Evidence recorded 2026-12-06 (host, hermetic, no network and no key):

- `tests/test_supervisor_state.py` → 11 passed (inheritance, keyed reducers, the
  step counter has no reducer, `test_repeated_tool_calls_in_one_step_are_kept_apart`).
- `tests/test_supervisor_privilege.py` → 14 passed (the table, ≤1 tool per agent, a denied
  call never reaches the dispatcher, strict mode, digest stability, a throwing tool
  becoming an error row).
- `tests/test_supervisor_agents.py` → 9 passed (four bodies, the confidence arithmetic,
  out-of-range detection).
- `tests/test_supervisor_routing.py` → 10 passed (ladder, legality, the empty-search
  loop, override, outage, step budget).
- `tests/test_supervisor_build.py` → 6 passed (the star, the gate as the only exit,
  every agent returning to the router, the other two graphs untouched).
- `tests/test_supervisor_gate.py` → 13 passed (one test per trigger, threshold
  configurability, `None` confidence not triggering, the three decisions).
- `tests/test_supervisor_e2e.py` → 6 passed: the REAL compiled graph on a `MemorySaver`
  completes when grounded, pauses when not, and resumes without duplicating the trail.
- `tests/test_estimate_supervisor_route.py` → 14 passed (200 / 422 / 404 / 409 / 502 / 503).
- `tests/test_streamlit_supervisor_tab.py` → 16 passed; `tests/test_supervisor_cli.py` → 5.
- `tests/test_agent_retrieval_backend.py` → 8 passed, including the new adapter.
- `uv run pytest -q` → **1566 passed, 25 skipped, 3 warnings**.

Evidence recorded 2026-12-06 (inside the running `api` container):

- After `docker compose restart api`: `graph_ready checkpointer=postgres`,
  `live_graph_ready`, **`supervisor_graph_ready`** — three graphs, one checkpointer.
- `GET /openapi.json` → **40 paths / 41 operations**, including the three
  `/v1/estimate/supervisor*` paths.
- Free probes: short transcript → **422**; unknown id on `/state` → **404**; an invalid
  `decision` → **422**.

### A real defect found while wiring it

`make_retrieval_backend` returns `(query, sectors) -> items`, but
`agent_tools.search_budgets` calls `backend(args)` with the validated `SearchBudgetsArgs`.
Handing the two-arg factory straight to `guarded_dispatch` raised `TypeError` INSIDE the
guard, which the dispatcher records as a soft `error` row — so every component searched,
found nothing, and the estimate looked ungrounded for no visible reason. Fixed with
`agent_retrieval.make_args_backend`, an adapter that takes the args object; the e2e test
proved it (the grounded run found its 40 h reference and did not pause).

Not verified yet: a real pause surviving an API restart **mid-pause** for this flow (the
checkpointer makes it durable; no test kills the container).

### Committed traces (2026-12-07)

Both DoD artifacts exist now, and neither was hand-written:

- `exercises/session-14/example_run_edge_case.txt` — a REAL billed run through the
  container: the edge-case transcript produced 7 components, only 5 with precedent, so
  `confidence` came out **0.229** against the 0.6 threshold and the gate tripped. The
  resume (`approve`) completed it at **190 h**, with the two unbudgeted components named
  in `errors` (`Multilingual Support`, `Dedicated HSM Provisioning`). Total model spend
  for the run: fractions of a cent (the router is `gpt-4o-mini`).
- `exercises/session-14/automated-mocked-test-20261207.txt` — the automated e2e with the
  HUMAN mocked (`--scripted`): a deterministic `complete_structured` stand-in and a
  scripted `approve`. No key, no network, no database — and the graph that ran is the
  production one (router, privilege checks, gate, reducers), so the file is reproducible
  by anyone.

The scripted run also exercised the gate's third trigger: its scripted corpus matches
only 1 of 5 components, so the grounded ratio (0.2) is under the 0.5 floor and the gate
paused even though the model reported `high` confidence — which is the whole point of a
deterministic confidence.

## Follow-ups

- Mutation scope: `supervisor/{supervisor,gate,privilege,state}.py` are the pure targets,
  already added to `[tool.mutmut]`; the gate itself has not been re-run.
