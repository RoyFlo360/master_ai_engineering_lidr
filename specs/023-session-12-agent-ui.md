# 023 — The Streamlit agent tab

- **Status:** Implemented
- **Date:** 2026-11-21
- **Scope:** `streamlit_agent_tab.py` (new), `streamlit_app_loader.py`,
  `streamlit_rag_tab.py` (toggle panel only)
- **Supersedes / Superseded by:** —

## Problem

The agent exists behind `POST /v1/estimate/agent` (spec 022) and a CLI, but the
Streamlit client has no surface for it. The exercise's own acceptance criteria talk
about *reading the trace*: without a UI, that means copying CLI output by hand.

## Goals

A fourth tab, **"Agentic estimate (manual loop)"**, where a transcript goes in and
three things come out:

1. the structured estimate — components, hours, confidence, assumptions;
2. the trace rendered as `STEP N` blocks with reasoning / action / observation;
3. `iterations`, `stopped_reason`, and the token/cost line.

Plus, in the RAG tab, the runtime toggle panel from spec 021, so gate-on versus
gate-off is one click.

## Non-goals

- Any estimation logic in the UI. The tab is an HTTP client and recomputes nothing.
- Persistence, history beyond `st.session_state`, or multi-user sessions.
- Changes to the typed or conversational tabs.

## Design

`streamlit_agent_tab.py` mirrors `streamlit_rag_tab.py`: pure helpers first
(`build_request_payload`, `summarise_run`, `trace_rows`, `component_rows`), then
`render_agent_tab(*, base_url, client, poster, history_key)`. All widget calls happen
inside the render function, so the module imports cleanly outside a Streamlit run.

`streamlit_app_loader.py` gains a fourth entry in `st.tabs` and a body that mirrors
the RAG tab's mount (`streamlit_app_loader.py:345-352`).

The no-recomputation rule is a test: a rendered cost must equal the payload's
`usage.cost_usd` exactly. A badge computed in the UI would be a second, untested
definition of something the API already decided.

## Contract

The tab posts to `POST /v1/estimate/agent` and renders:

- estimate table: component, hours, rationale;
- trace: one `STEP N` block per step, with reasoning, action and observation;
- footer: `iterations`, `stopped_reason`, `tokens_in`, `tokens_out`, `cost_usd`;
- a refusal (`stopped_reason=out_of_scope`, `estimate=null`) as `st.error` with the
  API's own `message`, not a generic warning — and the empty trace explained as "refused
  before any tool ran" rather than "the agent answered without calling any tool";
- errors (`422`/`500`/`502`/`503`) as `st.error` with a sentence a user can act on:
  `describe_api_error` names the offending field, the actual length and the bound for a
  422, the missing key for a 503, and the unreachable host for a transport failure. The
  raw `httpx` repr is never shown; the status goes in a caption.

`build_request_payload(transcript, *, max_iterations, top_k)` returns the exact
request body; `summarise_run(result)` returns
`{iterations, stopped_reason, tokens_in, tokens_out, cost_usd}`;
`trace_rows(trace)` returns one dict per step; `component_rows(estimate)` returns
one dict per component.

The RAG tab's toggle panel reads `GET /api/v1/config/retrieval`, writes through
`PUT`, and renders a `st.error` (not an exception) when the call fails.

## Verification

Evidence recorded 2026-11-21:

- `uv run pytest -q tests/test_streamlit_agent_tab.py` (8) — the four pure helpers,
  `render_agent_tab` with a fake client, the no-recomputation cost assertion, and a
  missing reasoning summary rendered explicitly.
- `uv run python -m py_compile streamlit_agent_tab.py streamlit_app_loader.py` — clean.
- Manual, against the compose stack: the fourth tab renders; a pasted logistics brief
  produces the estimate table, the `STEP N` trace and
  `iterations=7 · stopped=completed · tokens in/out=26425/3725 · cost=$0.014056`; the
  RAG tab's toggle panel reads the live config from `/api/v1/config/retrieval`.

Not verified: `st.session_state` persistence across a browser reload (the endpoint
is stateless by design, and a reload clears the tab's history).

**Amended 2026-11-22.** The tab now renders a refusal (`stopped_reason=out_of_scope`)
from the API's `message`, and translates a failed request through
`describe_api_error` instead of printing the raw `httpx` repr. Eight tests were added
to `tests/test_streamlit_agent_tab.py` (16 in that file; full suite 1210 passed, 24
skipped). The dated evidence above is the 2026-11-21 run and is left as recorded.

## Follow-ups

### DEFERRED — contradiction synthesis + `task_hours` (do this FIRST next session)

No part of the UI depends on it today. When `session_12_live`'s two-phase
`/structure` + `/hours` lands, this tab grows a checkpoint between the phases. Before
that plan, port `task_corpus` → `task_hours` → synthesis (gotcha 89); it is the most
time-consuming item in that branch.

### Other

- `st.session_state` history is client-side only; a reload clears it, which matches
  the stateless endpoint.
- No streaming. The agent's loop is not token-streamed, so the tab shows a spinner
  and then the full trace.
