# Session 12 report — the hand-written agent, plus `session_11_live` parity

Date: 2026-11-21. Branch `session-12-2026-09`.

## Outcome

Session 12 is implemented, verified live, and the suite is green:
**1193 passed, 24 skipped** (the 24 skips are the `postgres`-marked files).
Baseline before this session: 989. So **204 new tests**.

## What landed

**Group A — `session_11_live` parity**

- `RetrievedChunk.estimated_hours`, populated from chunk metadata in `_chunk_from_row`.
- `app/generation/rag/quality/augmentation.py` — compress + edge-load, pure;
  **wired into `orchestrator._ground` before assembly** and into
  `/v1/estimate/stages/assemble` (`augment` / `compress` / `reorder` → `augmented`).
- `app/generation/rag/quality/hallucination.py` — median numeric anchor + ONE
  batched judge call per estimate; `POST /v1/estimate/stages/verify`; wired into the
  chain at step 6.5 with a confidence downgrade.
- `/embeddings/index/{runs,jobs/{id},stats}`; `ChunkStore.corpus_stats`;
  `JobsRepository.set_documents_count`.
- `GET/PUT /api/v1/config/retrieval`, Redis-backed with a `Settings` fallback.

**Group B — the agent**

- `app/generation/agentic/{agent_schemas,agent_tools,agent_loop,router}.py`.
- `app/prompts/agentic_estimation/v1/{system,final_instruction}.j2` +
  `render_agent_prompt`.
- `AGENT_*` settings; `gpt-5-mini` in `MODEL_COSTS` (`0.25`/`2.00` per 1M), plus
  `gpt-5` (`1.25`/`10.00`, added 2026-11-22 — it is in the allow-list, so an unpriced
  entry reported `$0.00` for real spend);
  `get_async_openai_client`; `POST /v1/estimate/agent`.
- `scripts/run_agent_s12.py`; `exercises/session-12/` (the reference kit).

**Group C — the UI**

- `streamlit_agent_tab.py`, a fourth tab; the RAG tab's runtime toggle panel.

## Live verification (docker compose, real OpenAI key, 17 docs / 60 chunks)

**1. Simple transcript** — `run_agent_s12.py sample_transcript_simple.txt`:
5 iterations, natural stop, all three tools, `$0.0075`.

**2. The deliverable** — `sample_transcript_complex.txt --out ...`:
5 components, 4 of 5 searches returned hits, `calculate_estimate` → 655.5 h,
`validate_estimate` → 1 issue (a re-searched component), final 975.5 h, confidence
medium, **$0.0093**. The trace is `exercises/session-12/example_trace_complex.txt`
(7 `STEP` blocks).

**3. The UI, end to end** — pasted the logistics brief into the new tab and pressed
*Run agent*. `POST /v1/estimate/agent` → **200 OK**, 7 iterations, 10 steps,
**1069.4 h**, cost **$0.014056**. The run shows the loop *self-correcting*: the
first `validate_estimate` flagged the unbudgeted SAP component, the agent searched
again, found a reference, recomputed, and the second validation passed.

**4. The gate, live** — `POST /v1/estimate/stages/verify` with three lines against
a 100 h anchor:
`{total_lines: 3, grounded: 1, degraded: 1, insufficient: 1}` —
the 120 h line grounded (dev 0.2), the 900 h line degraded (dev 8.0), the
unsupported line insufficient. Exactly the designed decision table.

**5. The toggles, live** — `GET` → `PUT` → `GET` round-trips through Redis;
an unknown key is 422. `augmentation_compress` flipped off and back on and the store
reflected it.

**6. The public field, live** — `/v1/estimate/from-transcript` chunks now carry
`estimated_hours` (sample: `180.0, 120.0, 110.0, 50.0, 120.0`).

## Bugs found and fixed by running it (not by the tests)

Five defects that only a live run could surface. Each now has a test.

1. **The sector filter silently emptied every search.** The model guessed
   `["Fintech", "Financial Services"]`; the corpus label is `finance`. Exact match →
   zero items, and the simple-transcript run produced an all-zero estimate. Fixed by
   making the filter **fail-soft**: sector match is case-insensitive, and when a
   filter matches nothing but the unfiltered search had hits, the hits are returned
   marked `filters_ignored=true` and the summary says so.
   `test_agent_retrieval_backend.py`.
2. **`AUGMENTATION_*` and `SYNTHESIS_ENABLED` had no `Settings` field**, so every
   toggle read `false` while the gate ran with its own `True` default — the UI showed
   all three checkboxes unchecked. `test_runtime_config_wiring.py` pins the pairing.
3. **`/stages/verify` answered 502 on every call.** `kept_chunks` arrives as JSON
   objects; the gate did `chunk.chunk_id` on dicts. Fixed by validating each entry
   into a `RetrievedChunk`. `test_rag_quality_wiring.py`.
4. **Augmentation was never called.** The module existed and `AUGMENTATION_ENABLED`
   did nothing. Wired into the chain and the assemble route, with tests that prove
   the setting changes the context.
5. **A missing reasoning summary rendered as a bare dash**, indistinguishable from a
   broken trace. Now "(no reasoning summary emitted)".

## Post-report fix (2026-11-22) — the agent estimated a wooden house

Found by the user, not by the suite. `"Una casa de madera de 3 pisos con alberca y
jardin"` (100+ characters) returned a **5,929 h construction estimate** — architect,
structural, MEP, pool, pergola, contingency — with an empty trace. Two defects, one
cause:

1. **The loop treated "no tool calls" as success.** A turn with no `function_call`
   broke out of the loop with `stopped_reason="completed"` and then always ran the
   terminal `responses.parse(text_format=AgentEstimate)`. The model answered the
   house directly; the parse turned that answer into a structured, confident table.
2. **The system prompt never stated a scope.** It described *how* to decompose and
   search, so a non-software request had no rule to fail.

Fixed by an **evidence gate** in `run_estimation_agent`: the loop counts
`search_budgets` calls that returned at least one historical item. Zero evidence →
`stopped_reason="out_of_scope"`, `estimate=None`, **no final parse** (so the
refusal also costs less than the invention did), and a `message` that says why and
what to resend. The route keeps it a **200** — the RAG chain's `grounded=false`
convention — and the Streamlit tab renders the message with `st.error` instead of
the generic "stopped without producing an estimate". `system.j2` gained a Scope
paragraph so the model stops early rather than searching for a swimming pool.

Also fixed in passing: the tab's error path printed the raw `httpx` repr
(`Client error '422 Unprocessable Content' for url …`). `describe_api_error` now
translates 422 (naming the field, the actual length and the bound read from the
response's own `ctx`), 503, 502, 500 and an unreachable host into sentences with a
next step.

Tests: 8 new (`test_agent_loop`, `test_estimate_agent_route`, `test_agent_schemas`,
`test_streamlit_agent_tab`); three existing fixtures gained a search with hits so
they still reach the parse they were written to measure. Suite 1207 passed / 24
skipped. **Not verified live**: the model was not re-run against the house text to
confirm its wording, because that is a billed call and the gate is deterministic
regardless of what the model emits.

## Mutation gate — measured, and honestly discounted

`scripts/mutation_s12.ps1`, run in the container as gotcha 79 requires, with
`[tool.mutmut]` carrying all eight targets (Session 10's four + Session 12's four).

Reported: **1513 mutants, 1089 killed, 88 skipped, 2 timeout, 334 survived.**
Session-12's share: 326 of those survivors.

**The reported rate understates the suite, by a measured margin.** `mutmut` 3.8.1
mis-classifies mutants here. Five survivors sampled at random and applied by hand all
failed the selected tests:

- `reasoning={"EFFORT": ...}` (key rename) → 1 failure
- `enumerate(None)` in the judge → 2 failures
- `<=` → `<` on the reference bound → 1 failure
- `not component.reference_amounts` → `component.reference_amounts` → **10 failures**
- `getattr(line, None, False)` in `gate_line` → **10 failures**

The likely cause is that a mutant which *errors* (pytest exit 2) is not counted as
killed. Recorded as gotcha 96, with the instruction to verify a survivor by hand
before calling it a coverage gap.

Two genuine gaps the gate did reveal, both now closed: the loop's request payload
(the transcript) was never asserted, and parallel-call reasoning attribution was
untested. `test_agent_internals.py` covers both.

One real configuration bug it revealed: **a mutation target missing from
`pytest_add_cli_args_test_selection` reads as 100% survivors**, because no selected
test imports the module. Three new test files had been left out of the list; adding
them moved the kill count from 993 to 1089.

## Test taxonomy

| Category | Files |
| --- | --- |
| Unit | `test_rag_augmentation`, `test_rag_hallucination`, `test_agent_schemas`, `test_agent_tools`, `test_runtime_config` |
| Decision table | `test_agent_decisions`, `test_rag_quality_security`, `test_agent_internals` (bounds) |
| Integration | `test_corpus_index_api`, `test_estimate_agent_route`, `test_rag_quality_wiring` |
| Performance | `test_rag_quality_performance`, `test_agent_performance` |
| Security | `test_rag_quality_security`, `test_agent_security` |
| Maintainability | `test_agent_maintainability`, `test_runtime_config_wiring` |
| Gray box | `test_agent_loop`, `test_agent_retrieval_backend` |
| Mutation | `scripts/mutation_s12.ps1` (gate, not a pytest file) |

## Two pre-existing tests updated, not weakened

`tests/test_retrieval_route.py` (`CHUNK_KEYS`) and
`tests/test_estimate_transcript_route.py` (the assemble key set) both pin an exact
key set. The new public fields — `estimated_hours` and `augmented` — legitimately
extend that contract, so the sets gained one key each. Both assertions are still
exact equality.

## On the subagent plan

The delegation did not work: six children across four attempts produced no tests and
no code. The first spent 2.8M tokens reading; my brief left the batched-judge
contract ambiguous. Two later children raced for the same `tests/` write root and
were refused on spawn. The remaining two ran ~1 step per 2.5 minutes. All work was
then done in-session. Recorded rather than hidden.

## Not done

- **`README.md` prose** for the new endpoints and the fourth tab; the endpoints are
  in `AGENTS.md`, and `docs/architecture.md` / `docs/data-flows.md` are a follow-up.
- **The judge's rejection path on real output.** The live grounded run returned five
  `insufficient` lines (the model declined to ground), so the judge has only been
  exercised with fakes and with the free anchor, never against a real
  entailed/degraded pair from the corpus.
- **`synthesis_enabled`** is declared and inert — gotcha 89 and spec 020's follow-ups.
