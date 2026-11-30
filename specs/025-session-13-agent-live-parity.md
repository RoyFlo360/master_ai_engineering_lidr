# 025 — `session_12_live` parity: the deterministic wizard and the two-phase agent

- **Status:** Implemented
- **Date:** 2026-11-29
- **Scope:** `app/generation/rag/schemas.py` (wizard contracts + request models),
  `app/generation/rag/prompt_builder.py` (new),
  `app/prompts/rag_structure/v1/` (new),
  `app/generation/rag/estimate_router.py` (two stage routes),
  `app/generation/rag/agent_retrieval.py` (new),
  `app/domain/agent_estimation.py` (new conductor),
  `app/domain/schemas/agent_trace.py` (new shared contract),
  `app/generation/agentic/` (two loop entry points, `derive_task_hours`),
  `app/prompts/agentic_structure/v1/` + `app/prompts/agentic_hours_recovery/v1/` (new),
  `app/prompts/loader.py`, `app/main.py`
- **Supersedes / Superseded by:** extends spec 022 (the pre-work agent); consumes
  spec 024 (`task_hours`, `historical_task`)

## Problem

Our Session-12 agent is the **pre-work** single-shot loop: `run_estimation_agent`
(`app/generation/agentic/agent_loop.py:87`) runs one autonomous shot and returns
`AgentEstimate`. The reference's `session_12_live` re-aims the agent into the
estimation **wizard**: phase 1 proposes the module → task structure (`/structure`,
no hours), phase 2 runs the deterministic per-task consensus first and hands
**only the tasks it could not ground** to a recovery loop (`/hours`). That branch
also adds `agent_retrieval.make_retrieval_backend`, the module the Session-13
graph imports (`estimator/app/domain/graph/nodes.py:31`).

We have neither: no `GenerateResult`/`TaskHoursResult` wizard contracts, no
`/stages/structure` or `/tasks/hours`, no `agent_retrieval.py`, no conductor, no
`derive_task_hours`. Without them the graph has no retrieval adapter to import
and no deterministic comparison path.

## Goals

- The deterministic wizard: `GenerateResult`, `TaskHoursResult`, `WorkModule`,
  `TaskItem`, `TaskHoursEstimate`, `TaskNeighbor`,
  `POST /v1/estimate/stages/structure`, `POST /v1/estimate/tasks/hours`.
- `make_retrieval_backend(top_k=None, distance_threshold=None)` over our
  `retrieve()`, mapping each chunk to
  `{id, content_preview, sector, budget_id, estimated_hours, distance}`.
- `derive_task_hours(raw_args, *, consensus_fn)` — the agent decides the search,
  the injected consensus does the arithmetic; no LLM.
- `run_structure_agent` and `run_task_hours_recovery_agent` on the same manual
  Responses mechanics as spec 022.
- `app/domain/agent_estimation.py`: `agent_propose_structure`,
  `agent_estimate_task_hours`; the merge never overwrites a grounded row and the
  agent is never invoked when nothing is flagged.
- `POST /v1/estimate/agent/structure` and `POST /v1/estimate/agent/hours`.

## Non-goals

- Auth (`require_estimate_key`) and rate limiting — this repo is unauthenticated
  by design; the reference's auth tests do not port.
- The Rails wizard / human review UI. Our gate is "the caller edits the returned
  structure and calls `/hours`".
- Touching `GroundedEstimate`, `EstimatedTask` or `/v1/estimate/from-transcript`.
  The wizard contracts are **new** models; a structure-only tree is not squeezed
  into `GroundedEstimate`, whose totals are required ints.
- Re-implementing `calculate_estimate` as `derive_task_hours`. They are different
  tools; the first stays for `/agent`.

## Design

`AgentStep`/`AgentTrace` move to `app/domain/schemas/agent_trace.py` so `rag`
response schemas can carry a trace without importing `agentic` (a forbidden
sibling import). The `agentic` package re-exports them; `tests/test_agent_*`
keep working.

`agent_retrieval` lives in `rag`, not `agentic`: it wraps `retrieve()`, which is
rag's territory. The loop holds a structural callable and receives the backend
injected by the conductor, so neither sibling imports the other.

The conductor maps `AgentStructure` onto `GenerateResult` with
`estimated_hours=None` per task, and merges recovered hours only over rows whose
deterministic pass found nothing (`has_match=False`) or was flagged
(contradiction / low reliability). Prompts are J2 templates rendered through
`app/prompts/loader.py`; no prompt text in Python.

Hours, not engineer-days (the product unit, `GroundedEstimate.total_hours`).

## Contract

```
POST /v1/estimate/stages/structure   {"query": EstimationQuery} -> 200 GenerateResult
POST /v1/estimate/tasks/hours        {"modules": [TaskHoursModuleInput]} -> 200 TaskHoursResult
POST /v1/estimate/agent/structure    {"query", "model?", "reasoning_effort?", "persona?"} -> 200 GenerateResult
POST /v1/estimate/agent/hours        {"modules", "model?", "max_iterations?", "search_top_k?",
                                      "search_distance_threshold?", "persona?"} -> 200 TaskHoursResult
```

422 on a bad field; 502 on a provider failure (generic body); 503 when the agent
phase has no OpenAI key. The two deterministic stage routes return 502 on a
provider failure and 422 on validation, mirroring the sibling stage routes.

## Verification

Evidence recorded 2026-11-29:

- `uv run pytest -q tests/test_rag_wizard_schemas.py tests/test_estimate_wizard_routes.py tests/test_agent_retrieval_backend_s13.py tests/test_agent_live_phases.py tests/test_agent_conductor.py tests/test_estimate_agent_live_routes.py` → **22 passed**.
- `uv run pytest -q` → **1260 passed, 24 skipped, 3 warnings in 45.98s**.
- Routes present on the routers: `/v1/estimate/stages/structure`, `/v1/estimate/tasks/hours` (estimate router) and `/v1/estimate/agent/structure`, `/v1/estimate/agent/hours` (agentic router).

Not verified: a live agent run against the real corpus (billed), and the reference's `require_estimate_key` 401/429 posture, which this repo deliberately does not adopt.

## Follow-ups

- The graph (spec 026) imports `make_retrieval_backend`; it cannot land before
  this.
