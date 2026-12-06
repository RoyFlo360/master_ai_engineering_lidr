# Session 14 — the estimation flow as a supervisor of specialised agents

Session 13 made the flow an explicit graph: five nodes, edges written in `build.py`, a
checkpointer, a trace. It works — and for a process with a stable sequence, that linear
graph is the right answer.

Session 14 crosses a different line. Not "more nodes", but **who owns the control flow**:
the model decides what runs next. The graph becomes a **supervisor** that routes at
runtime to four specialised agents, each with at most one tool, and pauses for a person
when the estimate is not trustworthy enough to ship.

## The three levels

| Level | What it adds |
| --- | --- |
| 1 — Supervisor + agents | A hand-built `StateGraph` + `Command` router; four pure `state → partial update` agents; a typed state with keyed accumulators |
| 2 — Human-in-the-loop | Three deterministic triggers, `interrupt()` on the checkpointer, `status = "awaiting_human_review"`, a resume verb with approve / adjust / reject |
| 3 — Validation + audit | A declarative privilege table enforced **before** execution, and a `structlog` trail that reconstructs the run |

## The topology

```
        START
          │
          ▼
   ┌─▶ supervisor ──Command(goto)──┬──▶ requirements_extractor ──┐
   │                               ├──▶ budget_searcher ─────────┤
   │                               ├──▶ estimate_generator ──────┤
   └──────── static return ────────┼──▶ coherence_validator ─────┘
     edges                         │
                                   └──▶ human_review_gate ──▶ END
```

The five `supervisor → {agents, gate}` hand-overs are **not in the graph definition**:
`Command(goto=...)` draws them at runtime. That is the session.

## Least privilege

| Agent | Tools it may use |
| --- | --- |
| `requirements_extractor` | **none** (the model only) |
| `budget_searcher` | `search_budgets` |
| `estimate_generator` | `calculate_estimate` |
| `coherence_validator` | `validate_estimate` |
| `supervisor` | **none**: it routes |

`guarded_dispatch` checks the table **before** executing and records every attempt,
allowed or denied. A denied call never reaches the tool.

## Routing is the model's, but caged

The router asks the LLM for a `SupervisorDecision` (`next_agent` constrained to a
`Literal` + `reason`). Three deterministic brakes decide whether that choice survives:

1. **A step budget** (`SUPERVISOR_MAX_STEPS`) — cyclic edges plus an LLM router is how a
   graph ping-pongs forever.
2. **A legality guard** — rejects a target whose inputs do not exist yet, and re-visits of
   an agent that already acted.
3. **A deterministic fallback** — the dependency ladder. The graph terminates correctly
   even with the LLM completely broken, which is also what keeps the tests network-free.

Every decision lands in `routing_history` with its `reason` and its `source`
(`llm` / `fallback` / `limit`). A decision nobody can inspect is an act of faith.

## The human gate

The gate pauses on a **signal**, not on a schedule. Any of these is enough:

1. confidence below `SUPERVISOR_CONFIDENCE_THRESHOLD` (default 0.6);
2. a component outside the range its references imply;
3. fewer than `SUPERVISOR_MIN_GROUNDED_RATIO` (default 0.5) of the components have any
   precedent in the historical budgets.

The confidence is **deterministic**: the model's self-reported label scaled by the
grounded fraction, penalised per guardrail issue. The model cannot talk an ungrounded
estimate past the gate on its own say-so.

A paused run comes back `status = "awaiting_human_review"` and its state is held by the
checkpointer; `POST …/resume` continues it with `approve`, `adjust` or `reject`.

## Files (in this repo)

| File | What it is |
| --- | --- |
| `app/domain/graph/supervisor/state.py` | `SupervisorState` **inherited** from the live state + the two keyed accumulators |
| `app/domain/graph/supervisor/privilege.py` | `AGENT_PRIVILEGES`, `PrivilegeViolation`, `guarded_dispatch` (**Level 3**) |
| `app/domain/graph/supervisor/agents.py` | the four specialists, pure, reusing the Session-13 prompts and guardrails |
| `app/domain/graph/supervisor/supervisor.py` | the hand-built router: `Command(goto)` + three brakes |
| `app/domain/graph/supervisor/gate.py` | `review_reasons` (pure) + `human_review_gate` (`interrupt()`) — **Level 2** |
| `app/domain/graph/supervisor/build.py` | `build_supervisor_graph` — the star, `destinations=` explicit |
| `app/domain/graph/supervisor/contract.py` | snapshot → `SupervisorRunState` (pure; derives `awaiting_human_review`) |
| `app/domain/schemas/supervisor_estimation.py` | the HTTP contract |
| `app/routers/estimate_supervisor.py` | the three verbs (START / resume / state) |
| `scripts/run_supervisor_s14.py` | run the flow, print routing + audit + review |
| `streamlit_supervisor_tab.py` | the seventh tab: routing, audit trail, review card, resume |

## How to run

```bash
# Offline smoke: MemorySaver, one run, prints the routing and the audit trail.
uv run python scripts/run_supervisor_s14.py --memory --decision approve

# The deliverable trace: real retrieval + Postgres, auto-approve the gate.
docker compose exec api uv run python scripts/run_supervisor_s14.py \
    --transcript exercises/session-14/sample_transcript_edge_case.txt \
    --decision approve \
    --out exercises/session-14/example_run_edge_case.txt
```

Or use the **Supervisor (multi-agent)** tab in the Streamlit client: start a run, read the
routing history and the audit trail, and answer the review card.

## This folder's material

| File | What it is for |
| --- | --- |
| `sample_transcript_edge_case.txt` | designed to trip the gate: no precedent (a COBOL mainframe, a bespoke biometric driver), contradictory scope ("it is a form" vs. 400k events/s + SOC2 + FIPS), and a component disproportionate to any analogue |
| `sample_transcript_happy_path.txt` | a contrast: closed scope, a familiar identity provider, read-only integration, historical budgets that exist |
| `example_run_edge_case.txt` | the committed REAL run of the edge case (billed): the gate tripped at 0.229, a human approved |
| `automated-mocked-test-20261207.txt` | the automated e2e with the human mocked (`--scripted`), committed and reproducible offline |

**Honest note about the corpus.** With the real ingested corpus both transcripts can still
trip the gate, because the confidence is `label × grounded-ratio − 0.1 × issues` and a
couple of ungrounded components pull it under 0.6. That is the gate working, not a bug.

**Committed traces (2026-12-07).**

| File | How it was produced |
| --- | --- |
| `example_run_edge_case.txt` | a REAL run (`--transcript sample_transcript_edge_case.txt --decision approve`), billed: confidence **0.229**, the gate tripped, the human approved, 7 components / **190 h**, 2 unbudgeted components named in `errors` |
| `automated-mocked-test-20261207.txt` | the automated e2e with the HUMAN mocked (`--scripted`): a deterministic stand-in for the model, a scripted `approve`, no key, no network — the real router, privilege checks and gate |

```shell
# The automated one: free, deterministic, reproducible anywhere
uv run python scripts/run_supervisor_s14.py --scripted --decision approve \\
    --out exercises/session-14/automated-mocked-test-20261207.txt

# The real one (billed): real retrieval + Postgres, a real model routing
docker compose exec api uv run python scripts/run_supervisor_s14.py \\
    --transcript exercises/session-14/sample_transcript_edge_case.txt \\
    --decision approve \\
    --out exercises/session-14/example_run_edge_case.txt
```

## "Done" criteria

- The supervisor is hand-built with `StateGraph` + `Command`; every routing decision is in
  `routing_history`.
- Each agent holds at most one tool; the extractor holds none, and a denied call never
  reaches the tool.
- The state is typed, inherits `EstimationState`, and has keyed accumulators that survive
  a resume without duplicating rows.
- A run completes and returns the estimate with its `status`.
- The human gate pauses on confidence and persists in the checkpointer; the endpoint
  returns `status = "awaiting_human_review"`.
- The resume verb continues from the checkpoint with the human's decision.
- A trace exists of a run that pauses and resumes.

## Tests

Network-free, key-free, database-free: a scripted router + `MemorySaver`.

```bash
uv run pytest -q tests/test_supervisor_state.py tests/test_supervisor_privilege.py \
    tests/test_supervisor_agents.py tests/test_supervisor_routing.py \
    tests/test_supervisor_build.py tests/test_supervisor_gate.py \
    tests/test_supervisor_e2e.py tests/test_estimate_supervisor_route.py
```

## Where the trace lands

A **completed** run is written to `exercises/session-14/runs/<timestamp>-<id>/` automatically
the moment the tab renders it — no button to remember. A **paused** run is written only if
you press **Save run bundle**, so you can keep the pause on disk without finishing it.

| File | What it holds |
| --- | --- |
| `routing.jsonl` | one line per supervisor decision: the agent, the model's own reason, and whether the model or the fallback chose |
| `audit.jsonl` | one line per agent action, denials included |
| `run_state.json` | the whole run state exactly as the API returned it |
| `estimate.md` | the estimation report (headline totals, per-module breakdown) |
| `checkpoint.txt` | id, state, status, pending gate, `thread_id` |
| `logs.txt` | the routing and audit trails, rendered for reading |

`runs/` is gitignored; the committed example trace is added by the deliverable run below.