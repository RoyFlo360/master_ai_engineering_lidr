# 022 — The hand-written estimation agent

- **Status:** Implemented
- **Date:** 2026-11-21
- **Scope:** `app/generation/agentic/` (new: `agent_schemas.py`, `agent_tools.py`,
  `agent_loop.py`, `router.py`), `app/prompts/agentic_estimation/v1/` (new),
  `app/prompts/loader.py`, `app/config.py`, `app/dependencies.py`,
  `app/services/llm_wrapper.py` (the `MODEL_COSTS` entry), `app/main.py`,
  `scripts/run_agent_s12.py` (new), `exercises/session-12/` (new)
- **Supersedes / Superseded by:** —

## Problem

The estimation pipeline is **fixed**: reformulate → retrieve → generate. A real
transcript that mixes several unrelated components (say a business backend, an ERP
integration and a mobile app) needs one budget search per component, and how many
searches are needed is only knowable after reading the transcript. A fixed pipeline
cannot decide that.

## Goals

An agent that receives a transcript, decomposes it, searches historical budgets per
component, computes a deterministic estimate, optionally validates it, and returns
the structured estimate **plus a trace of its reasoning**.

- Three tools, flat `strict: true` Responses schemas: `search_budgets`,
  `calculate_estimate`, `validate_estimate`.
- A **manual** reason → act → observe loop over the OpenAI Responses API
  (`client.responses.create`), chained with `previous_response_id`.
- The trace renders as `STEP N / reasoning / action / observation`.
- `POST /v1/estimate/agent` exposes it; a CLI produces the deliverable.
- `search_budgets` **wraps** our Session-9/10 `retrieve()`. It does not re-implement
  retrieval.

## Non-goals

- **Contradiction synthesis and `task_hours` — deferred. See Follow-ups.**
- The two-phase `/structure` + `/hours` route of `session_12_live`.
- `app/domain/agent_estimation.py`, `agent_trace.py`, `agent_retrieval.py`.
- Auth, rate limiting, Redis-backed state.
- Any change to `GroundedEstimate` or `/v1/estimate/from-transcript`.

## Design

This is the one **deliberate exception** to "every LLM call goes through
`LLMWrapper`". The loop drives the raw Responses API because seeing the loop is the
whole exercise. `agent_loop` must not import `LLMWrapper`; a maintainability test
pins it so nobody "fixes" it.

`AgentEstimate` is deliberately light and distinct from `GroundedEstimate`, which
enforces per-line citation integrity — a contract the agent's final parse could not
satisfy.

`search_budgets` wraps `retrieve(query=…)` (our pipeline embeds internally;
`pipeline.py:180`). Its retrieval backend is injectable, so the loop can be tested
with no database. `filters` are post-filters on `chunk.sector` / `chunk.project_year`
because our store filters on distance only; `component_type` is a query hint and is
documented as such.

Cost: the raw call bypasses the usage ledger, so the agent reads `response.usage`
into `AgentRunResult.usage` and prices it through
`llm_wrapper._estimate_cost` after adding `gpt-5-mini` to `MODEL_COSTS`.

## Contract

```
POST /v1/estimate/agent
{"transcript": "…100..50_000 chars…", "max_iterations": 10,
 "top_k": null, "model": null}
→ 200 {estimate: AgentEstimate|null, trace: {steps:[…]}, iterations: int,
       stopped_reason: "completed"|"max_iterations"|"no_final_estimate"|"out_of_scope",
       usage: {tokens_in, tokens_out, cost_usd}|null, message: str|null}
→ 422 short/long transcript, bad bounds, unknown field, model outside allow-list
→ 503 no OPENAI_API_KEY
→ 502 provider failure (generic body)
```

```python
class SearchBudgetsFilters(BaseModel):
    sectors: list[str] | None = None      # post-filter on chunk.sector
    component_type: str | None = None     # query hint only
    year_min: int | None = None           # post-filter on chunk.project_year
    year_max: int | None = None

class AgentStep(BaseModel):
    step: int; reasoning_summary: str | None
    tool: str; tool_args: dict; observation: str

class AgentComponent(BaseModel):
    name: str; estimated_hours: float; cited_chunk_ids: list[int]; rationale: str

class AgentEstimate(BaseModel):
    components: list[AgentComponent]; total_hours: float
    assumptions: list[str]; confidence: Literal["low", "medium", "high"]

class AgentRunResult(BaseModel):
    estimate: AgentEstimate | None; trace: AgentTrace
    iterations: int
    stopped_reason: Literal["completed", "max_iterations", "no_final_estimate",
                            "out_of_scope"]
    usage: AgentUsage | None = None
    message: str | None = None        # why a refusal happened, in the user's terms
```

**Evidence gate (amended 2026-11-22).** An estimate requires at least one
`search_budgets` call that returned a historical item. A run with none ends as
`out_of_scope` with `estimate=null` and the final parse skipped, so an out-of-domain
transcript cannot be turned into a table of hours. The route answers **200**: the
refusal is an answer, not a transport error. Gotcha 98 records the failure that
motivated it and the two limits of an evidence-based (rather than
classifier-based) scope rule.

Settings: `AGENT_MODEL="gpt-5-mini"`, `AGENT_REASONING_EFFORT="medium"`,
`AGENT_MAX_ITERATIONS=10`, `AGENT_SEARCH_TOP_K=5`,
`AGENT_SEARCH_DISTANCE_THRESHOLD=0.6`.
`MODEL_COSTS["gpt-5-mini"] = {"input": 0.25, "output": 2.00}` and
`MODEL_COSTS["gpt-5"] = {"input": 1.25, "output": 10.00}` — every model in
`ALLOWED_AGENT_MODELS` must have a rate, or the route would report `$0.00` for real
spend (`tests/test_llm_wrapper.py` asserts the pairing).

`calculate_estimate`: median of the reference amounts × `(1 + CONTINGENCY_FACTOR)`,
rounded to 1 dp; a component with no references costs `0.0` and is flagged
`unbudgeted` — never invented.

`validate_estimate` flags: an unbudgeted component; hours outside
`[min(refs)×0.5, max(refs)×2.0]`; a non-positive total; `|total − sum| > 0.5`;
a total above 20 000 h.

Prompts live at `app/prompts/agentic_estimation/v1/{system,final_instruction}.j2`,
rendered by `render_agent_prompt` — never f-strings (rules/development.md).

CLI: `scripts/run_agent_s12.py <transcript> [--model …] [--effort …]
[--max-iterations N] [--out PATH]`, exit 1 and a clear message without
`OPENAI_API_KEY`.

## Verification

Evidence recorded 2026-11-21 (`uv run pytest -q`, branch `session-12-2026-09`):

- `tests/test_agent_schemas.py`, `test_agent_tools.py`, `test_agent_decisions.py`,
  `test_agent_retrieval_backend.py`, `test_agent_internals.py`, `test_agent_loop.py`,
  `test_agent_performance.py`, `test_agent_security.py`,
  `test_agent_maintainability.py`, `test_estimate_agent_route.py`,
  `test_agent_cli.py` — all green.
- Live, CLI, simple transcript: 5 iterations, natural stop, all three tools, $0.0075.
- Live, CLI, `sample_transcript_complex.txt`: 5 components, 4 of 5 searches hit,
  `calculate_estimate` → 655.5 h, `validate_estimate` flagged the re-searched
  component, final 975.5 h, $0.0093; trace at
  `exercises/session-12/example_trace_complex.txt` (7 `STEP` blocks).
- Live, UI: `POST /v1/estimate/agent` → 200, 7 iterations, 10 steps, 1069.4 h,
  $0.014056 — the run re-searches a component after a validation flag, then passes.
- The sector filter was found fail-open by the live run (a guessed `"Fintech"`
  emptied the search); it is now fail-soft and `test_agent_retrieval_backend.py`
  pins it.

Not verified: a corpus in which every component has references (the shipped corpus
leaves SAP-like scopes unbudgeted, which is why the live traces show one).

## Follow-ups

### DEFERRED — contradiction synthesis + `task_hours` (do this FIRST next session)

The reference's `session_12_live` adds two-phase `/structure` + `/hours`, and its
phase-2 path imports `task_hours.estimate_all` → `quality.synthesis.synthesize_range`
→ the 20k-line `data/task_corpus.json`. None of that is built here. Port order next
session: `task_corpus` + `historical_task` chunk type → `task_hours` → synthesis →
the two-phase route. It is the most time-consuming item in that branch; do not
half-port it. Recorded as gotcha 89 in `AGENTS.md`.

### Other

- Agent spend is reported in the response but never reaches `GET /api/v1/usage`
  (process-local ledger, gotcha 2).
- `component_type` never filters. If a real filter is wanted, it needs a metadata key
  and a store predicate.
- The reference's `reference_retrieval.py` stub is not ported: our pipeline works, and
  a stub would be a second retrieval path to maintain.
