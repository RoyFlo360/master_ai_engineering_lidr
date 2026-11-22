# Session 12 plan — `session_11_live` parity first, then the hand-written agent, then the UI tab

- **Status:** **APPROVED 2026-11-21** — implementation in progress. All twelve
  decisions are settled (§5, §11). Specs `020`–`023` written (Draft). Test-first
  execution per §7.
- **Sources:** `docs/instrucctions-missing/instructions_session12.md` (the brief,
  now present, 4.9 KB) and `docs/instrucctions-missing/MISSING-session12.md` (the
  gap analysis, 43 KB).
- **Baseline (measured today):** branch `session-12-2026-09`, HEAD `db4c502` "Add
  session 11 files" (2026-11-15), tree clean, `uv run pytest -q` → **989 passed,
  24 skipped, 3 warnings in 29.95s** (skips are the `postgres`-marked files).
- **Reference freezes:** two, because this plan intentionally does two things.
  - `origin/session_11_live` @ `9f41307` "session 11 completed" (34 files,
    +2278/−18 over `origin/session_11`) — the substrate we now implement first.
  - `origin/session_12` @ `492d467` "solved pre exercise session 12" (16 files,
    +1787/−1 over `session_11_live`) — the agentic layer.
  - `origin/session_12_live` @ `4489a73` remains **out of scope**; it is consulted
    only for naming precedent (`/v1/estimate/agent/*`), never ported.
  - `estimator-web/` excluded from every git command and every conclusion.

---

## 1. What the brief settles, and what it leaves open

`instructions_session12.md` was written after the gap analysis, so it answers part
of it. This is the mapping; everything not on the "answered" side becomes a
question in §11.

### 1.1 Answered by the brief

| Gap-analysis item | Brief text | Resolution |
| --- | --- | --- |
| D2 — agent model | "OpenAI's Responses API (`client.responses.create`) using `gpt-5-mini`" and `reasoning={"effort": "medium"}` | `AGENT_MODEL = "gpt-5-mini"`, `AGENT_REASONING_EFFORT = "medium"` |
| D1 — endpoint or not | "The business backend remains unaware of the loop; it simply sends the transcript and receives the structured estimate" | An HTTP route is implied; the UI request below makes it mandatory |
| D3 — hours out of retrieval | "`search_budgets` … Returns: a list of historical items, including their amounts and metadata" + "Do not reimplement it" | Retrieval must surface hours; the contract field is the only honest way |
| D5 — student kit | "Materials from the `session_12` branch: `sample_transcript_simple.txt`, `sample_transcript_complex.txt`, `reference_retrieval.py`, `calculate_estimate_skeleton.py`" | Ship both transcripts; stub and skeleton optional (we already have a real pipeline) |
| D7 — third tool | "Optional extension: add a third tool, `validate_estimate` … invoked as the final step" | Optional in the brief; recommended here |
| D8 — `session_11_live` | Your instruction in this request: "the session_11_live part should be implemented first" | In scope, as Group A below |

### 1.2 Not addressed anywhere — still ours to decide

| # | Question | Why the brief cannot settle it |
| --- | --- | --- |
| P1 | `filters` shape: the brief says `component_type` + `date_range`; the reference has `sectors` + `component_type`; our metadata has `client_sector` + `year` | Three different shapes; `date_range` maps to `project_year` only if we say so |
| P2 | `session_11_live` scope: all six workstreams, or the four the agent path can use | The brief never mentions the S11-live quality stack |
| P3 | Runtime toggles: Redis-backed layer or `Settings` booleans | Ours is a configuration-led repo with no runtime-config module |
| P4 | Synthesis on contradiction (`HourRange`) | Depends on `task_hours`, which we do not have and which needs a different corpus |
| P5 | Migration for a `halfvec` index | Ours is one table, already indexed (`0003_rag_hnsw_index`) |
| P6 | Endpoint contract: path, request/response shape, auth | The brief describes the backend, not the route |
| P7 | Spend reporting for a raw Responses call | Unmentioned; it bypasses `LLMWrapper` and the ledger |
| P8 | Where the agent's system prompt lives | Brief says "write the agent's system prompt"; our prompt law says a template file |
| P9 | Judge/aux model for the S11-live gate and compression | The brief names `gpt-5-mini` for the agent only |

---

## 2. What the brief asks for, in this repo's terms

| Brief item | What it becomes here |
| --- | --- |
| Agent receives a transcript, decomposes it | `app/generation/agentic/agent_loop.py::run_estimation_agent` |
| `search_budgets` wraps S9–S10 retrieval | a `RetrievalBackend` adapter calling `app/generation/rag/retrieval/pipeline.py::retrieve` |
| `calculate_estimate` deterministic | `agent_tools.py`, median + contingency, no LLM |
| Manual reason→act→observe loop, `previous_response_id` | the loop, `store=True`, `call_id` echo |
| Trace per iteration | `AgentStep` / `AgentTrace.render()` → `STEP N` blocks |
| Structured estimate returned | `AgentEstimate` (light, separate from `GroundedEstimate`) |
| `strict: true` flat JSON Schemas | three tool dicts, `additionalProperties: false` at every level |
| Optional `validate_estimate` | third tool, numeric guardrails |
| Deliverable: trace for `sample_transcript_complex.txt` | `scripts/run_agent_s12.py --out` (a **billed** run, §10) |
| "No UI required" | superseded by your instruction: a Streamlit tab (§6, Group C) |

---

## 3. Conflicts and discrepancies found while reading the brief against the repo

### 3.1 "Python 3.11+" vs our `requires-python = ">=3.14"`

`pyproject.toml:9`. Ours is a stricter floor, so the brief's requirement is
satisfied. No action; recorded so nobody "lowers" it.

### 3.2 "OpenAI Responses API + `gpt-5-mini`" vs a DeepSeek-first service

`app/config.py:40` sets `PRIMARY_MODEL = "deepseek/deepseek-flash"`;
`DEFAULT_FALLBACK_MODEL = "gpt-4o-mini"` (`app/config.py:24`); `MODEL_COSTS`
(`app/services/llm_wrapper.py:39-46`) contains **no `gpt-5-mini` entry**. The
agent's raw Responses call therefore needs:

- a working `OPENAI_API_KEY` — the CLI and the route must fail loudly when it is
  absent, because a DeepSeek-only `.env` is a *valid* configuration here
  (`validate_api_key_for_provider`, `app/config.py:157-159`);
- **no** LiteLLM fallback: a provider outage is a hard failure, unlike every other
  flow. This is a documented consequence, not a bug to fix.

**Recommendation:** `AGENT_MODEL = "gpt-5-mini"` (brief), plus a `MODEL_COSTS`
entry for the two `gpt-5*` ids so D9's cost figure is not silently `$0.00`.

### 3.3 "`search_budgets` wraps your retrieval" vs a contract without hours

`retrieve()` (`app/generation/rag/retrieval/pipeline.py:130-144`) returns
`RetrievalResult` whose chunks are `RetrievedChunk`
(`app/generation/rag/retrieval/schemas.py:29-46`) — **no `estimated_hours`**. The
figure exists in the corpus: `component_metadata` writes
`"estimated_hours": component.estimated_hours` into the JSONB column
(`app/embedding_pipeline/chunking/structural.py:65-75`), and `_chunk_from_row`
reads the sibling keys but not that one (`pipeline.py:62-87`).

**Recommendation (D3, confirmed by §1.1):** add the field to the contract. It is
the smallest change that keeps "do not reimplement retrieval" true, and it is
**shared with the `session_11_live` gate**, which needs the same number for its
numeric anchor — which is a second reason to do Group A first.

### 3.4 The brief's `filters` vs what our store can filter

The brief: `filters` object with e.g. `component_type`, `date_range`. The
reference: `sectors`, `component_type`, and only `sectors` is used. Ours:
`ChunkStore.search` filters on distance only
(`app/embedding_pipeline/store/repository.py:92-140`); `chunk_type` is the
constant `BUDGET_COMPONENT` (`repository.py:29`); the JSONB holds `client_sector`
and `year`.

**Recommendation:** schema `{sectors: [str] | null, component_type: str | null,
year_min: int | null, year_max: int | null}`; `sectors` and the year window are
post-filters in the adapter over `RetrievedChunk.sector` / `.project_year`;
`component_type` stays a **query hint** and is documented as not a filter. Never
claim a filter that does not filter (the gap analysis's §5 warning).

### 3.5 "No UI required" vs your instruction

The brief says a console or file trace suffices. You asked for a Streamlit tab.
**Your instruction wins** — Group C adds it. Its existence forces the HTTP route:
a Streamlit tab cannot call an in-process function across the API boundary the way
the other three tabs work (`streamlit_app_loader.py:40-42` imports only types,
never services).

### 3.6 Prompt as a Python string vs our prompt law

`rules/development.md:107-122`: no f-strings, templates under
`app/prompts/<use_case>/<version>/<role>.j2`, rendered by the loader;
`app/services/llm_service.py::build_system_prompt` is the single grandfathered
exception.

**Recommendation:** `app/prompts/agentic_estimation/v1/system.j2` +
`final_instruction.j2`, rendered through a new `render_agent_prompt` in
`app/prompts/loader.py`. The agent's *tool* schemas stay in Python (they are not
prompt text, they are a wire contract).

### 3.7 `responses.parse(text_format=…)` on `openai` 3.3.0

`pyproject.toml:16` allows `>=1.0.0,<3.13`; `uv.lock:2291` resolves **3.3.0**. The
reference relies on `client.responses.create`, `.parse(text_format=AgentEstimate)`,
`previous_response_id`, `store=True` and `reasoning={...}`. **Not verified by a
live call here.** Phase B0 includes a no-billing smoke test (`AsyncOpenAI`
construction + attribute presence); the first real call happens in Group D.

### 3.8 `session_11_live` sits on a substrate we deliberately do not have

The reference's S11-live delta assumes S10-live: three chunk tables, a `halfvec`
HNSW index (migration `0005`), a Redis runtime-config layer, and
`task_hours` with a `historical_task` chunk type. Ours: one `chunks` table
(`app/embedding_pipeline/store/models.py:98-132`), `vector_cosine_ops` HNSW
(`0003_rag_hnsw_index`), no `app/foundation/`, no `task_hours`. Group A adapts
each port rather than copying it; §8 records where.

---

## 4. What this plan builds

### 4.1 Group A — `session_11_live` in our terms

| # | Reference artefact | Our adaptation | Depends on |
| --- | --- | --- | --- |
| L0 | — | `RetrievedChunk.estimated_hours: float \| None` (`schemas.py:29-46`), populated in `_chunk_from_row` (`pipeline.py:62-87`) | nothing |
| L1 | `quality/augmentation.py` (73) | same four pure functions; hook after retrieval in `orchestrator._ground` (`orchestrator.py:135-142`) and in `/v1/estimate/stages/assemble` | L0 (ids only) |
| L2 | `quality/hallucination.py` (243) + `LineGate`/`HallucinationReport` | same numeric anchor + strict judge; judge through `LLMWrapper.complete_structured`; new `/v1/estimate/stages/verify`; confidence downgrade on a `confidence_pct` scale | L0, L1 |
| L3 | `quality/synthesis.py` (106) + `HourRange` | **conditional** — see §P4/D5; needs neighbour hours we do not index | L2 |
| L4 | `index_service.py` (89) + `corpus_index.py` (155) + `JobsRepository.set_documents_count` | `CorpusIndexService` over our `RagIngestService`; `POST /embeddings/index/runs`, `GET /embeddings/index/jobs/{id}`, `GET /embeddings/index/stats` | nothing |
| L5 | `app/foundation/llm/runtime_config.py` (336) + `/api/v1/config/retrieval` | **adopted (D6)** — adapted as `app/runtime_config.py`; no `app/foundation/` tree here | L1–L3 |
| L6 | migration `0005_session11_hnsw_multi_index` (58) | **not ported** — one table, one matching operator class, index already exists | — |

### 4.2 Group B — the agent

- `app/generation/agentic/agent_schemas.py` — tool-argument models, `AgentStep` /
  `AgentTrace` (+ `render()`), `AgentComponent` / `AgentEstimate` / `AgentRunResult`.
- `app/generation/agentic/agent_tools.py` — three flat `strict: true` schemas,
  `search_budgets`, `calculate_estimate`, `validate_estimate`, `dispatch_tool`,
  `RetrievalBackend` + a `default_retrieval_backend` over our `retrieve()`.
- `app/generation/agentic/agent_loop.py` — `run_estimation_agent`, the manual loop.
- `app/prompts/agentic_estimation/v1/{system,final_instruction}.j2` + loader entry.
- `app/config.py` — `AGENT_*` block after `:118`.
- `app/dependencies.py` — `get_async_openai_client()` beside `:291`.
- `app/routers/` or `app/generation/agentic/router.py` — `POST /v1/estimate/agent`.
- `scripts/run_agent_s12.py` (CLI) + `exercises/session-12/` (or `data/agent_samples/`)
  with the two transcripts.

### 4.3 Group C — the UI

- `streamlit_agent_tab.py` — pure helpers (`build_request_payload`,
  `summarise_run`, `trace_rows`, `component_rows`) + `render_agent_tab(*, base_url,
  client, poster, history_key)`, mirroring `streamlit_rag_tab.py:451-469`.
- `streamlit_app_loader.py` — a fourth tab, `st.tabs` at `:166-168` gains
  "Agentic estimate (manual loop)"; the body mirrors `:345-352`.
- What it shows: the final estimate (components, hours, confidence, assumptions),
  **the trace as `STEP N` blocks with reasoning / action / observation**, the
  iteration count and `stopped_reason`, the token/cost line (D9), and a sidebar
  panel for the runtime toggles (D6) so a run can be replayed with the gate or
  augmentation switched off.

### 4.4 The contracts this plan creates

```python
# app/generation/rag/retrieval/schemas.py (L0)
class RetrievedChunk(BaseModel):
    ...
    estimated_hours: float | None = None   # from metadata["estimated_hours"]

# app/generation/agentic/agent_schemas.py (B1)
class SearchBudgetsFilters(BaseModel):
    sectors: list[str] | None = None        # post-filter on chunk.sector
    component_type: str | None = None       # QUERY HINT ONLY — nothing filters on it
    year_min: int | None = None             # post-filter on chunk.project_year
    year_max: int | None = None

class AgentStep(BaseModel):
    step: int; reasoning_summary: str | None
    tool: str; tool_args: dict; observation: str

class AgentEstimate(BaseModel):
    components: list[AgentComponent]   # name, estimated_hours, cited_chunk_ids, rationale
    total_hours: float
    assumptions: list[str]
    confidence: Literal["low", "medium", "high"]

class AgentRunResult(BaseModel):
    estimate: AgentEstimate | None
    trace: AgentTrace
    iterations: int
    stopped_reason: Literal["completed", "max_iterations", "no_final_estimate"]
    usage: AgentUsage | None = None    # D9: tokens_in, tokens_out, cost_usd

# POST /v1/estimate/agent  (B4)
class AgentEstimateRequest(BaseModel):
    transcript: str = Field(min_length=100, max_length=50_000)
    max_iterations: int = Field(default=10, ge=1, le=50)
    top_k: int | None = None            # overrides AGENT_SEARCH_TOP_K
    model: str | None = None            # overrides AGENT_MODEL, never silently
```

`AgentUsage` is `{tokens_in, tokens_out, cost_usd}`, priced through
`llm_wrapper._estimate_cost` after adding `"gpt-5-mini": {"input": 0.25,
"output": 2.00}` to `MODEL_COSTS` (same units as every existing entry: `/
1_000_000`, `llm_wrapper.py:64`). An unknown model still prices at `0.00` and logs
`model_not_in_cost_table` — the entry is what stops `gpt-5-mini` from hitting that
path (gotcha 6).

The estimate contract for the *pipeline* is untouched: `GroundedEstimate`,
`EstimatedTask` and `/v1/estimate/from-transcript` do not change shape. `AgentEstimate`
is a second, deliberately light model (`MISSING-session12.md` §2).

---

## 5. Decisions needed

| # | Decision | Options | Recommendation | Impact if deferred |
| --- | --- | --- | --- | --- |
| D1 | `session_11_live` scope | (a) L0–L2 + L4 only · (b) (a) + L5 runtime toggles · (c) full, including L3 synthesis | **(b)** — everything except synthesis; L5 is what makes the quality stages demonstrable per-request | (a) makes the gate always-on with no way to A/B it; (c) drags a second corpus in |
| D2 | Package location | (a) `app/generation/agentic/` · (b) `app/services/agent.py` | **(a)** — sibling of `rag/`, matches the reference and our generation split | A later move touches every import and the boundary docs |
| D3 | `estimated_hours` on `RetrievedChunk` | (a) add it · (b) adapter queries the store · (c) regex the content | **DECIDED 2026-11-21: (a).** Add `estimated_hours: float \| None = None`, read from `metadata["estimated_hours"]`; it is a public field on `/v1/retrieval/search`, so AGENTS.md + `docs/data-flows.md` change with it | — |
| D4 | `filters` shape | (a) `sectors` + `component_type` (reference) · (b) `sectors` + `component_type` + `year_min`/`year_max` | **DECIDED 2026-11-21: (b).** The year window is the brief's `date_range`; `sectors` and the years are post-filters on `chunk.sector` / `chunk.project_year`, `component_type` is a query hint only | — |
| D5 | Synthesis (`HourRange`) | (a) defer · (b) port `task_hours` + a task corpus first · (c) fixture-only demo | **DECIDED 2026-11-21: (a) — deferred.** Nothing on the agent path reads a range; `session_12_live` needs it, and that ordering is recorded in spec 020's follow-ups and gotcha 89 | — |
| D6 | Toggles | (a) Redis `RuntimeRetrievalConfig` + `PUT /api/v1/config/retrieval` · (b) `Settings` booleans only | **(a)** if you want an A/B demo in the UI; else **(b)** | With (b) every toggle flip needs a restart |
| D7 | `validate_estimate` | (a) ship it · (b) two tools | **DECIDED 2026-11-21: (a) — three tools.** Deterministic, cheap, and it gives the trace a verification step | — |
| D8 | Agent route | (a) `POST /v1/estimate/agent` (single call, returns estimate + trace) · (b) two-phase `/structure` + `/hours` (the live branch's shape) | **(a)** — the brief describes one call; (b) is session-12-live material | The UI tab cannot exist without a route |
| D9 | Spend reporting | (a) read `response.usage` into `AgentRunResult.usage` and price it · (b) accept invisible spend | **(a)** — one field, and `MODEL_COSTS` needs the `gpt-5*` entry anyway | `GET /api/v1/usage` under-reports and the cost of a run is unreconstructable |
| D10 | Kit home | (a) `exercises/session-12/` (reference layout) · (b) `data/agent_samples/` · (c) transcripts only, under `evals/fixtures/` | **(b)** — we have no `exercises/` tree and `data/` is where fixtures live | A misplaced tree is a later `git mv` plus doc churn |
| D11 | Judge / compression model | (a) `gpt-5-mini` (reference) · (b) `gpt-4o-mini` (in `MODEL_COSTS` today) | **(b)** for L1/L2 — cheaper, already priced, and the gate is a classifier, not a reasoner; the *agent* keeps `gpt-5-mini` per the brief | An unpriced model reports `$0.00` (gotcha 6) |
| D12 | Spec numbering | (a) four specs · (b) fewer | **DECIDED 2026-11-21: (a) — split.** `020` gate + augmentation · `021` corpus expansion + runtime toggles · `022` agent · `023` UI, each with its own verification section. All four carry the deferred-synthesis note (§13). **Written only after this plan is approved** | — |

Open questions that are not decisions but a choice of emphasis are collected in §11.

---

## 6. Phases

Each phase ends with `uv run pytest -q` green unless it says otherwise. TDD ordering
is per §7: QA writes the failing tests for a phase, backend makes them pass.

### Group A — `session_11_live` parity

**A0 — Baseline, specs, and the shared contract (0.5 day).**

- Specs `020` (augmentation + semantic gate), `021` (corpus expansion + runtime
  toggles), `022` (agent), `023` (Streamlit agent tab) — Draft. Each carries the
  deferred-synthesis note (§13).
- **L0**: `estimated_hours: float | None = None` on `RetrievedChunk`
  (`app/generation/rag/retrieval/schemas.py:29-46`); read it in `_chunk_from_row`
  (`pipeline.py:62-87`) from `metadata.get("estimated_hours")`; leave it `None`
  when the key is absent.
- Extend `tests/test_retrieval_row_mapping.py` and `tests/test_hybrid_retrieve.py`;
  update the `/v1/retrieval/search` response documentation (AGENTS.md endpoint
  row, `docs/data-flows.md`) in the same change (closeout rule).
- **Verify:** `uv run pytest -q tests/test_retrieval_row_mapping.py
  tests/test_hybrid_retrieve.py tests/test_search_endpoint.py` → green. Row mapping
  covers present / absent / non-numeric metadata (§7.3), and `test_hybrid_retrieve.py`
  proves the field survives fusion and rerank — the two ways it could be silently
  dropped. The full suite is 989 + the new cases.

**A1 — Augmentation (0.5 day).**

- `app/generation/rag/quality/augmentation.py`: `extract_key_points`,
  `compress_chunk`, `reorder_edge_loaded`, `augment_chunks` (pure, no I/O, no LLM
  in the extractive path).
- Hook in `orchestrator._ground` after retrieval and **before**
  `assemble`/`sources_of` (`orchestrator.py:133-142`), so one inclusion decision
  still governs `assemble`, `sources_of` and `included_chunks` (gotcha 84).
- `/v1/estimate/stages/assemble` gains `augment` / `compress` / `reorder` flags and
  `augmented` in the response (`app/generation/rag/estimate_router.py:332-360`).
- **Verify:** `uv run pytest -q tests/test_rag_augmentation.py` → green (unit: order,
  edge-loading, ids immutable, `sources_of` unchanged). Plus
  `tests/test_rag_quality_performance.py::test_augmentation_is_linear_in_chunks`
  (§7.3) — augmentation must not become quadratic when the context budget grows.

**A2 — Semantic hallucination gate (1 day).**

- `app/generation/rag/schemas.py`: `LineVerdict`, `LineGate`,
  `HallucinationReport` (adapted from the reference, `LineGate` status
  `grounded | degraded | insufficient`).
- `app/generation/rag/quality/hallucination.py`: `_chunk_hours` (field first,
  `Estimated hours:` regex as fallback — the chunker template is frozen at
  `structural.py:37`), `numeric_anchor`, `gate_line`, `judge_estimate`,
  `gate_estimate`; judge via `LLMWrapper.complete_structured` with the model from
  D11.
- `orchestrator._ground` step 6.5: gate the estimate, log
  `hallucination_report`, and **downgrade `confidence_pct`** (ours is `int`, not
  the reference's `Literal`) when a grounded line is degraded.
- New `POST /v1/estimate/stages/verify` with `use_judge: bool` so the arithmetic
  half is demonstrable for free.
- **Verify:** `uv run pytest -q tests/test_rag_hallucination.py` → green (unit: anchor
  within tolerance, anchor miss degrades, judge rejection degrades, ungrounded is
  `insufficient`, `use_judge=False` builds no LLM call; chain test shows the
  confidence drop). Plus the decision table and hostile-input cases in
  `tests/test_rag_quality_security.py` (anchor band × present/absent, and
  `Estimated hours: 999999` in chunk text), and
  `tests/test_rag_quality_performance.py::test_gate_makes_one_judge_call_per_estimate`
  — the batching property, asserted by counting fake calls, not by timing.

**A3 — Corpus expansion (1 day).**

- `app/generation/rag/index_service.py` — `CorpusIndexService` over our
  `RagIngestService` (`app/embedding_pipeline/ingest_service.py:58`), one document
  at a time, cancellable, progress-counted.
- `app/routers/corpus_index.py` — `POST /embeddings/index/runs` (202),
  `GET /embeddings/index/jobs/{job_id}`, `GET /embeddings/index/stats`
  (**one** collection: `budget`).
- `JobsRepository`-equivalent: our persistence has
  `app/persistence/repositories/` — add a `set_documents_count` if the job model
  can carry it, otherwise expose progress from the job row as-is.
- **Verify:** `uv run pytest -q tests/test_corpus_index_api.py` → green: 202 + poll
  to `completed`, 404 unknown job, stats totals, and the duplicate-`source_path`
  case (gotcha 51). Security rows live in the same file: 201-document batch is 422,
  unknown field is 422, and the job's `error_message` never carries a provider key
  or a document's text.

**A4 — Runtime toggles (0.5–1 day).**

- `app/runtime_config.py` (Redis, key-per-toggle, `Settings` defaults as fallback)
  + `GET/PUT /api/v1/config/retrieval` exposing `hallucination_gate_enabled`,
  `augmentation_enabled`, `augmentation_compress`, `augmentation_reorder`,
  `synthesis_enabled` (declared, inert — §13) and the numeric knobs. Degrades to
  `Settings` when Redis is unreachable — same posture as `EstimationSemanticCache`
  (gotcha 11).
- The Streamlit RAG tab gains the toggle panel (D6) so gate-on vs gate-off is one
  click, not an `.env` edit and a restart.
- **Verify:** `uv run pytest -q tests/test_runtime_config.py` → green: the decision
  table (Redis value / `Settings` default / Redis unreachable), unknown key 422, and
  an out-of-range numeric knob 422. This file also pins that a failed toggle read
  degrades to the default instead of raising — the same posture as gotcha 11.

**A5 — Docs and closeout for Group A (0.5 day).**

- `AGENTS.md` (Layout, endpoints, flow table, gotchas: "the gate grades
  entailment, `verify_citations` grades referential integrity"), `README.md`,
  `docs/architecture.md`, `docs/data-flows.md`, `docs/decisions.md`,
  `specs/README.md` index, spec statuses → Implemented with real evidence.
- **Verify:** `uv run pytest -q tests/test_docs_links.py`.

### Group B — the agent

**B0 — Settings, client, prompt (0.5 day).**

- `AGENT_MODEL`, `AGENT_REASONING_EFFORT`, `AGENT_MAX_ITERATIONS`,
  `AGENT_SEARCH_TOP_K`, `AGENT_SEARCH_DISTANCE_THRESHOLD` in `app/config.py` after
  `:118`; `gpt-5`/`gpt-5-mini` added to `MODEL_COSTS` (`llm_wrapper.py:39-46`) if
  D9 is adopted.
- `get_async_openai_client()` beside `app/dependencies.py:291`, returning `None`
  without `OPENAI_API_KEY`.
- `app/prompts/agentic_estimation/v1/{system,final_instruction}.j2` +
  `render_agent_prompt` in `app/prompts/loader.py`.
- **Verify:** `uv run pytest -q tests/test_config.py`, a new test that the factory
  returns `None` without a key, and a no-network template render test.

**B1 — Agent schemas (0.5 day).**

- `agent_schemas.py` with the three families and `AgentTrace.render()` (control
  characters stripped, `STEP N` layout).
- **Verify:** `uv run pytest -q tests/test_agent_schemas.py` → green: the three
  families construct, `AgentTrace.render()` emits `STEP N` blocks and strips control
  characters, and an empty trace renders its documented placeholder instead of
  raising.

**B2 — Agent tools + retrieval adapter (1 day).**

- Three flat `strict: true` schemas with `additionalProperties: false` at every
  object level; `search_budgets` validating arguments before dispatch;
  `calculate_estimate` (median + contingency, `unbudgeted` = 0 h and visible);
  `validate_estimate`; `dispatch_tool`; `default_retrieval_backend` calling
  `retrieve(query=…)` (note: **`query=`, not `query_embedding=`** — our pipeline
  embeds internally, `pipeline.py:130-144`) with the D4 filters as post-filters.
- **Verify:** `uv run pytest -q tests/test_agent_tools.py tests/test_agent_decisions.py`
  → green. Unit: median + contingency, `unbudgeted` costs 0 and is visible, the sum,
  and an injected async backend. Decision table: every `validate_estimate` branch,
  alone and in combination, plus the `search_budgets` argument matrix (§7.2).
  `tests/test_agent_performance.py` proves the adapter calls `retrieve` **once** per
  query and that the sector/year post-filters never widen the result.

**B3 — The loop (1 day).**

- `run_estimation_agent`: `responses.create` → `function_call` scan → dispatch →
  `function_call_output` with the same `call_id` → `previous_response_id` →
  natural stop or `max_iterations` → terminal `responses.parse(text_format=AgentEstimate)`.
- Error observations instead of raises; parallel tool calls attributed to one
  reasoning summary; `stopped_reason` in all three states.
- **Verify:** `uv run pytest -q tests/test_agent_loop.py` → green, and this is the
  **gray-box** file: a scripted `AsyncOpenAI`-shaped fake (no `openai` import, no
  network) asserts the `create` kwargs (`tools=`, `reasoning=`, `store=True`,
  `previous_response_id`), the `call_id` echo with a JSON **string** output, the
  parallel-call reasoning attribution, and all three `stopped_reason` outcomes.

**B4 — Route (0.5 day).**

- `POST /v1/estimate/agent` (D8) with `response_model=AgentEstimateResponse`,
  mapping "no OpenAI key" to a 503 and a provider failure to a 502 with no
  exception text.
- **Verify:** `uv run pytest -q tests/test_estimate_agent_route.py` → green: 200
  success shape, the full validation matrix (transcript 99 / 100 / 50 000 / 50 001,
  `max_iterations` bounds, unknown field), 503 without a key, 502 on a provider error
  with no exception text. `tests/test_agent_security.py` adds the hostile rows: an
  instruction-like transcript cannot change the tool schema, and a `model` outside
  the allow-list is refused rather than billed.

**B5 — CLI and samples (0.5 day).**

- `scripts/run_agent_s12.py`: positional transcript, `--model`, `--effort`,
  `--max-iterations`, `--out`, and a clear exit 1 without `OPENAI_API_KEY`.
- The two transcripts under the D10 home; a `--stub`-free design (we have a real
  pipeline; the reference's stub stays unported unless you ask).
- **Verify:** `uv run python scripts/run_agent_s12.py --help` exits 0 with no
  network; `tests/test_agent_cli.py` covers argument parsing and the exit-1 path
  without a key. `tests/test_agent_maintainability.py` (also B5) pins the structural
  invariants: no `torch`/`streamlit`/`ragas` import from the agentic package,
  `agent_loop` does not import `LLMWrapper`, prompts are `.j2` only, and every tool
  schema is `strict` with `additionalProperties: false` at every object level.

### Group C — the Streamlit tab

**C1 — The tab (1 day).**

- `streamlit_agent_tab.py` with the pure helpers first (payload build, run summary,
  trace rows, component rows) and `render_agent_tab` second, following
  `streamlit_rag_tab.py:451-469` exactly.
- Fourth tab in `streamlit_app_loader.py:166-168`; the body mirrors `:345-352`.
- Renders: the estimate table, the trace as `STEP N` blocks (reasoning / action /
  observation), `iterations`, `stopped_reason`, and usage/cost when D9 is adopted.
  Errors (422/500/502/503) as `st.error` with status and body.
- **Verify:** `uv run python -m py_compile streamlit_agent_tab.py
  streamlit_app_loader.py`; `uv run pytest -q tests/test_streamlit_agent_tab.py`
  → green (unit: the four pure helpers; gray box: `render_agent_tab` with a fake
  client renders the trace, the estimate and each error state; plus the
  no-recomputation test — the rendered cost equals the payload's cost byte-for-byte).
  Then a manual run against a live API.

### Group D — verification, mutation gate and the deliverable

- `uv run pytest -q` green; `tests/test_docs_links.py` green.
- Streamlit, all four tabs, against the compose stack.
- **The mutation gate (D-MUT).** `scripts/mutation_s12.ps1` plus the second
  `[tool.mutmut]` scope (§7.4), run inside the container. Exit gate: **≥90% of the
  mapped mutants killed**, every survivor triaged in the report as
  *equivalent* / *mis-reported* / *not worth killing*. This is a manual gate, not a
  pytest file, and it is what justifies the claim that the suite has teeth.
- The billed run: `scripts/run_agent_s12.py sample_transcript_complex.txt --out
  <path>` — **authorized 2026-11-21**. It needs a working `OPENAI_API_KEY`, the
  Postgres stack up and the corpus ingested.
- A session report (`session12_report.md`) with the trace excerpt, the observed
  acceptance criteria, the four-category test inventory, and the mutation numbers
  (killed / mapped / unmapped / survivors), mirroring `session11_report.md`.

**Estimate:** Group A 3.5–4.5 days (A2 and A3 dominate), Group B 4 days,
Group C 1 day, Group D 1 day (the mutation run adds ~half a day, mostly triage).
Total **10–11 days** of code and docs, plus one billed run. The mutation gate is not
optional: without it "the suite has teeth" is an opinion.

---

## 7. TDD protocol and the test strategy

Same operating model as Session 11 — architect holds the contract, QA writes the red
suite, backend makes it green, ownership is disjoint — plus an explicit test taxonomy
so "the suite has teeth" is a claim with evidence behind it.

### 7.1 The protocol

1. **Red first, per phase.** QA writes the failing tests for a phase's contract
   before any implementation exists in that phase. The phase's *Verify* line runs
   and fails for the right reason (assertion, not import error).
2. **Backend turns it green.** A backend agent may not weaken, skip, `xfail` or
   rewrite a QA test. A test that encodes the wrong contract escalates to the
   architect, who decides and records the decision here.
3. **One behavioural assertion per test**, except where the sequence *is* the
   contract (the agent loop, the corrective retry), where the assertion is the
   invariant — `tests/test_sessions_acb.py` precedent.
4. **Hermetic always.** No network, no `.env`, no Redis, no provider key, no
   Postgres in `tests/`. Settings via `tests/factories.build_settings`; seams via
   `app.dependency_overrides`; fakes in `tests/factories.py` (rules/testing.md).
   Postgres-only cases are separate `postgres`-marked files, skipped by default.
5. **The owner map is the collision guard.** Two agents never touch the same file.

| Owner | Files |
| --- | --- |
| QA-A | `tests/test_retrieval_row_mapping.py`, `tests/test_hybrid_retrieve.py`, `tests/test_rag_augmentation.py`, `tests/test_rag_hallucination.py`, `tests/test_rag_quality_performance.py`, `tests/test_rag_quality_security.py` |
| QA-B | `tests/test_corpus_index_api.py`, `tests/test_runtime_config.py`, `tests/test_agent_tools.py`, `tests/test_agent_decisions.py`, `tests/test_agent_performance.py`, `tests/test_agent_security.py` |
| QA-C | `tests/test_agent_schemas.py`, `tests/test_agent_loop.py`, `tests/test_estimate_agent_route.py`, `tests/test_agent_cli.py`, `tests/test_agent_maintainability.py`, `tests/test_streamlit_agent_tab.py` |
| BE-A | `app/generation/rag/quality/*`, `app/generation/rag/schemas.py`, `orchestrator.py`, `estimate_router.py`, `context_assembler.py`, `app/generation/rag/retrieval/{schemas,pipeline}.py` |
| BE-B | `app/generation/agentic/*`, `app/prompts/agentic_estimation/v1/*`, `app/prompts/loader.py`, `app/config.py`, `app/dependencies.py`, `app/services/llm_wrapper.py` (the `MODEL_COSTS` entry only) |
| BE-C | `app/routers/corpus_index.py`, `app/generation/rag/index_service.py`, `app/runtime_config.py`, `streamlit_agent_tab.py`, `scripts/run_agent_s12.py`, `scripts/mutation_s12.ps1` |
| Architect | `specs/020–023`, `streamlit_app_loader.py`, `pyproject.toml` (`[tool.mutmut]`), docs, report, closeout |

### 7.2 The eight categories

Every category below is required, not optional. The file names follow the repo's
existing convention (`test_embedding_security.py`, `test_retrieval_performance.py`,
`test_retrieval_maintainability.py`), so a reader can find the category by name.

| Category | What it proves | Shape here |
| --- | --- | --- |
| **Unit** | Pure logic: schemas, validators, the anchor arithmetic, the cost function, the trace renderer | Construct inputs directly; no app, no client |
| **Decision table** | A rule set is total and ordered: every combination maps to exactly one outcome | `@pytest.mark.parametrize` over the full truth table, one row per combination |
| **Integration** | The pieces wired: HTTP status + body, dependency overrides, job row lifecycle, pipeline ordering | `TestClient` + overrides; fake provider; temp SQLite where persistence is involved |
| **Performance** | The workload is bounded: call counts, `ceil(n/batch)`, linearity, a generous wall-clock ceiling | Fake the slow dependency and count calls; assert a ceiling, never a benchmark |
| **Security** | Hostile input: caps, unknown fields, duplicate ids, no secret/exception leakage, free text cannot alter structured output | `TestClient` with adversarial payloads |
| **Maintainability** | Structural invariants the type system cannot express: import direction, lazy heavy imports, no f-string prompts, defaults match docs | Read source text / subprocess `sys.modules` check |
| **Gray box** | The wire contract and control flow are right *without* a real provider: request kwargs, `call_id` echo, tool schema shape, response shape | Real HTTP/app path, one fake at the provider seam |
| **Mutation** | The suite actually fails when the decision logic changes | `mutmut` over scoped modules, judged on the mapped rate |

**Decision tables, concretely** — these are the ones this session needs, and each is a
file, not a paragraph:

- `tests/test_agent_decisions.py` — the `validate_estimate` rule table: component with
  no reference × hours in range × total matches × total plausible → `{ok, issues}`.
  One row per issue, plus the all-clean row, plus a row where two issues coexist (the
  function must report both).
- Same file — `search_budgets` argument validation: query empty / filters null /
  year_min > year_max / unknown key → accept or reject, one row each.
- `tests/test_estimate_line_schema.py` (extended) — the `EstimatedTask` integrity
  truth table: `grounded × sources × hours` = 8 combinations, exactly 2 valid.
- `tests/test_rag_quality_security.py` — the numeric anchor table:
  hours below / inside / above the tolerance band × anchor present / absent.

**Gray box, defined for this repo.** It is neither a pure unit test (there is a real
router, real schemas, real serialization) nor a true integration test (the provider is
faked). It is the only category that can prove the *wire* facts the brief cares about:
the tool schema is flat and `strict: true`, each `function_call_output` carries the
matching `call_id` as a JSON **string**, and the route's response matches
`response_model` field-for-field. The agent loop is exercised end to end through
`/v1/estimate/agent` with a scripted fake client injected at the provider seam — the
same shape as `tests/test_estimation_v1.py`'s keyword assertions, but on the wire.

### 7.3 Per-group test inventory

**Group A — quality stages**

- Unit: `test_rag_augmentation.py` (pure transforms), `test_rag_hallucination.py`
  (anchor + gate-line), `test_runtime_config.py` (resolution order).
- Decision table: the anchor matrix in `test_rag_quality_security.py`; the toggle
  precedence table in `test_runtime_config.py` (Redis value / Settings default /
  unreachable).
- Integration: `test_retrieval_row_mapping.py` extended (`estimated_hours` present /
  absent / non-numeric → `None`), `test_hybrid_retrieve.py` extended (the field
  survives fusion and rerank), `test_corpus_index_api.py` (202 → poll → 200, 404
  unknown job, stats totals).
- Performance: `test_rag_quality_performance.py` — augmentation is O(n) in chunks;
  the gate makes **exactly one** judge call per estimate regardless of line count
  (the batching property, asserted by counting fake calls); the anchor path makes
  **zero** calls when `use_judge=False`.
- Security: `test_rag_quality_security.py` — a chunk whose `content` contains
  `Estimated hours: 999999` must not let a degraded line pass; control characters in
  chunk text cannot corrupt the report; no chunk text or prompt text in a log event.
- Maintainability: extend `test_retrieval_maintainability.py` — `quality/` imports no
  torch, the gate never imports the agentic package, and no f-string prompt exists.

**Group B — the agent**

- Unit: `test_agent_schemas.py` (constructors + `render()`), `test_agent_tools.py`
  (`calculate_estimate` median/contingency/unbudgeted, argument validation).
- Decision table: `test_agent_decisions.py` as above.
- Integration: `test_estimate_agent_route.py` — success shape, the full validation
  matrix (transcript bounds, `max_iterations` bounds, unknown field), 503 no key,
  502 provider error with no exception text.
- Performance: `test_agent_performance.py` — iteration ceiling is enforced; a
  transcript that triggers N parallel calls issues **one** `responses.create` per
  turn, not per call; the CLI's default `max_iterations` matches the documented one.
- Security: `test_agent_security.py` — transcript at 50 001 chars is 422; a
  transcript containing instruction-like text cannot change the tool schema or the
  `stopped_reason`; the response body never carries a provider message or a key;
  a `model` override that is not in an allow-list is rejected rather than billed.
- Maintainability: `test_agent_maintainability.py` — the agentic package imports no
  `torch`/`streamlit`/`ragas`; `agent_loop` imports `LLMWrapper` **not at all** (the
  deliberate exception, pinned so nobody "fixes" it); the two prompts exist as `.j2`
  and no Python file builds prompt text; each tool schema has `strict: true` and
  `additionalProperties: false` at every object level (a structural walk, not a
  string match).
- Gray box: `test_agent_loop.py` — the scripted fake client asserts the `create`
  kwargs (`tools=`, `reasoning=`, `store=True`, `previous_response_id`), the
  `call_id` echo as a JSON string, parallel-call attribution, and the three
  `stopped_reason` outcomes.

**Group C — the UI**

- Unit: `test_streamlit_agent_tab.py` — `build_request_payload`, `summarise_run`,
  `trace_rows`, `component_rows` as pure functions with fixtures.
- Integration/gray box: the same file drives `render_agent_tab` with a fake client
  and asserts it renders the trace, the estimate and the error state; plus a test
  that **no number is recomputed in the UI** — a rendered cost must equal the
  payload's cost byte-for-byte (the rule that keeps the tab a client, not a second
implementation).
- Maintainability: the tab module is importable with no Streamlit run
  (`test_streamlit_agent_tab.py` imports it at module scope, which fails loudly if
  widget code runs at import time).

### 7.4 Mutation testing — the "teeth" gate

`uv run pytest -q` proves the tests pass. `mutmut` proves they would **fail** if the
logic changed. It is a manual/CI gate, never collected by pytest (a full run re-runs
the suite once per mutant).

- **Scope, second file set.** `[tool.mutmut]` in `pyproject.toml` currently scopes
  Session 10 (`fusion`, `pipeline`, `reranker`, `repository`). Session 12 adds a
  second run with its own `source_paths` and its own script, `scripts/mutation_s12.ps1`
  (modelled on `scripts/mutation_s10.ps1`, which already gates on the **mapped**
  rate and writes `var/mutation_s10_report.txt`).
- **Targets** (decision logic only, not the whole tree):
  `app/generation/agentic/agent_tools.py` (the cost arithmetic and every
  `validate_estimate` branch), `app/generation/agentic/agent_loop.py` (the stop
  conditions and the `call_id` echo), `app/generation/rag/quality/hallucination.py`
  (the anchor comparison and the status mapping), `app/runtime_config.py` (the
  resolution order).
- **Test selection must be updated in the same change.** `mutmut` maps a mutant only
  if a selected test reaches it; `pytest_add_cli_args_test_selection` must gain
  `test_agent_tools.py`, `test_agent_decisions.py`, `test_agent_loop.py`,
  `test_rag_hallucination.py`, `test_runtime_config.py`. A new mutation target with
  no matching selection is a configuration bug that reads as 0% kill.
- **Windows.** `mutmut` does not run on native Windows (gotcha 79). Run it inside the
  Linux `api` container: `docker compose exec api sh -c "cd /srv/app && uv run mutmut run"`.
- **Judging.** Threshold as in Session 10 — the **mapped** rate is the gate; unmapped
  mutants are reported, never counted. Each survivor is triaged as
  *killed-but-mis-reported* / *equivalent* (with the reason the mutation is
  unobservable) / *not worth killing*. Do not lower the threshold to make a run pass.
- **`also_copy`** already names `app`, `data`, `evals`, `scripts`, `examples`; the new
  `exercises/` tree must be added or the CLI test cannot import its fixtures.
- **Expected first-run result.** Session 10 went 262 → 479 killed after new tests. The
  Session-12 targets are smaller and more arithmetic-heavy, so a first run in the
  70–85% mapped range is normal; the plan's exit gate is **≥90% mapped**, with every
  survivor triaged in `session12_report.md`.

### 7.5 Suite invariants the new tests must not break

- Runtime stays in the same order of magnitude (~30 s today, 989 tests). No test
  imports `openai`, `torch`, `streamlit`, `ragas` or reaches a network.
- Destructive Postgres fixtures scope their deletes by a marker (gotcha 77).
- Mutation targets never let a mutated default reach a real model: an autouse stub on
  the provider factory turns `rerank=True`-style mutations into fast failures instead
  of a 120 MB download recorded as a timeout.
- `tests/test_docs_links.py` stays green; every new spec is linked from both
  `specs/README.md` and `docs/decisions.md`.

---

## 8. Deliberate differences — do not converge

| # | Ours | Reference | Why |
| --- | --- | --- | --- |
| 1 | Raw Responses API for the agent | same | The loop is the exercise; do not "fix" it into `LLMWrapper` |
| 2 | `confidence_pct: int` | `confidence: Literal[...]` | Two contracts; the agent gets the `Literal`, the pipeline keeps the percentage |
| 3 | One `chunks` table, `budget_component` | three tables, `historical_task` | Spec 015 / gotcha 53; the vocabulary difference is cosmetic here |
| 4 | `vector_cosine_ops`, no migration `0005` | `halfvec_cosine_ops` | Matching operator class; an unused index is worse than none |
| 5 | Runtime config under `app/runtime_config.py` | `app/foundation/llm/runtime_config.py` | Ours has no `app/foundation/`; same behaviour, one module, not a package tree |
| 6 | `retrieve(query=…)` embeds internally | `retrieve(query_embedding=…)` | Our pipeline owns embedding (`pipeline.py:180`); do not pass a vector in |
| 7 | No `historical_task` corpus | `task_hours` + corpus | L3 is deferred (D5) |
| 8 | No auth on `/v1/estimate/*` | `X-API-Key` | Documented posture of this repo |
| 9 | No `exercises/` tree (D10) | `estimator/exercises/` | We place fixtures where our repo places fixtures |
| 10 | Reference stub not ported | `reference_retrieval.py` | Our pipeline works; a stub would be a second retrieval path to maintain |

---

## 9. Acceptance criteria → evidence

| Criterion | Proven by |
| --- | --- |
| More than one component and more than one `search_budgets` call | `tests/test_agent_loop.py` happy path asserts `tools_used.count("search_budgets") == 2`; the live trace shows it |
| `calculate_estimate` is called with the components and references | same test; trace step numbers |
| The agent terminates on its own | natural-stop test plus the `max_iterations` safeguard test (`estimate is None`, no final parse) |
| A coherent structured estimate | `AgentEstimate` parse in the loop test; the live run for the real thing |
| The trace shows reasoning + action + observation per step | `AgentTrace.render()` test plus the Streamlit tab rendering the real trace |
| The quality stages of `session_11_live` exist and are demonstrable | A1/A2/A3 tests; `/v1/estimate/stages/verify` for the free arithmetic half |
| The UI can exercise the agent | Group C test + a manual run |

### 9.1 Every criterion has a test category behind it

Rendered as a list, not a 9-column table, because the category per criterion is what
matters and a wide table does not survive a terminal.

- **>1 component, >1 `search_budgets` call** — gray box (`test_agent_loop.py`) and
  mutation (`agent_loop.py` is a target: the stop-condition mutants must die).
- **`calculate_estimate` called with components and references** — unit
  (`test_agent_tools.py`), decision table (`test_agent_decisions.py`), performance
  (`test_agent_performance.py`: one `retrieve` per query), gray box, mutation
  (`agent_tools.py`: the contingency constant and the median must be pinned).
- **Self-terminates** — unit, performance (iteration ceiling), gray box (all three
  `stopped_reason` outcomes), mutation (`agent_loop.py` stop conditions).
- **Coherent structured estimate** — unit (`test_agent_schemas.py`), integration
  (route returns the parsed estimate), gray box (the `parse` call and its
  `text_format`), mutation.
- **Trace per step** — unit (`render()`), maintainability (control-character
  stripping is a source invariant), gray box (the `create` kwargs that make a
  reasoning summary possible), mutation.
- **S11-live stages** — unit, decision table (anchor matrix, toggle precedence),
  integration (`test_corpus_index_api.py`), performance (one judge call per
  estimate), security (hostile chunk text, no leakage), maintainability (import
  direction), gray box (`/stages/verify`), mutation (`hallucination.py`,
  `runtime_config.py`).
- **UI exercises the agent** — unit (the four pure helpers), integration (render with
  a fake client), security (error bodies), maintainability (importable without a
  Streamlit run), gray box (no value recomputed in the UI). **No mutation column**:
  the tab is a client, and mutating presentation code proves nothing about logic.

Every other criterion must have at least one row in each category it plausibly
belongs to, or it is asserted by prose rather than by a test.

---

## 10. Risks

1. **Scope is now two sessions in one plan.** Group A is ~2.5–4.5 days of work whose
   only connection to the agent is `RetrievedChunk.estimated_hours` and a shared
   judge model. If you want the agent working sooner, D1(a) + D5 deferral is the
   lever. This is the largest risk in the plan and it is a scheduling risk, not a
   technical one.
2. **A real API key is mandatory for Group B onward.** A raw Responses call has no
   LiteLLM fallback; a DeepSeek-only deployment is valid and the agent will refuse
   it with 503 rather than fail at the first billed attempt.
3. **Agent spend is invisible to `GET /api/v1/usage` even with D9.** Reading
   `response.usage` into `AgentRunResult` reports the cost *in the response*, but the
   run still records nothing into the process-local ledger (gotcha 2), so the totals
   endpoint will not see it. That gap is deliberate and stays.
4. **`gpt-5-mini` needs its `MODEL_COSTS` entry or every run reads `$0.00`.**
   Decided (D9): `{"input": 0.25, "output": 2.00}`. The risk is the entry being
   forgotten while the usage field is added — gotcha 6's bug in a new place.
5. **`responses.parse` on `openai` 3.3.0 is unverified.** B0 includes an attribute
   smoke test; the first genuine call is in Group D and is billed.
6. **Our corpus is small.** 60 budget-component chunks; a four-component transcript
   may leave one or two unbudgeted, and `calculate_estimate` will say so at 0 h.
   That is honest behaviour, not a failure, but "coherent estimate" is not
   guaranteed by the data.
7. **Augmentation changes what the model reads but not what `chunks[]` returns.**
   Compression rewrites chunk text for the prompt only; an operator comparing the
   UI's chunk list with the prompt will see different text. Document it in the
   response (`augmented: true`) and in the gotcha list.
8. **The gate's numeric anchor depends on hours being parseable.** With L0 the
   field is authoritative; the regex fallback exists only for chunks written before
   it. If a corpus is re-ingested without `estimated_hours`, the anchor silently
   degrades — the gate reports `insufficient`, which is correct but easy to
   misread as a code bug.
9. **Two confidence scales now coexist.** `GroundedEstimate.confidence_pct` and
   `AgentEstimate.confidence`. The Streamlit tabs must not conflate them; the
   agent tab shows the `Literal`, the RAG tab the percentage.
10. **The S11-live ports are adaptations, not copies.** Each one needs its own
    test; a straight port would import three tables we do not have.

---

## 11. What I need from you before writing code

Answer in one line each. Items 1–6 and 10 are now settled; what follows is the
effective state.

**Settled 2026-11-21**

| # | Answer |
| --- | --- |
| D1 | Implement **all** of Group A: augmentation, gate, corpus expansion, runtime toggles |
| D6 | Redis-backed runtime toggles **exposed in the Streamlit UI** |
| D5 | Synthesis **deferred**, sequenced for `session_12_live` (spec 020 follow-ups, gotcha 89, §13) |
| D8 | **One** route: `POST /v1/estimate/agent` |
| D9 | Report usage and price it; `gpt-5-mini` = `0.25` input / `2.00` output per 1M |
| D10 | The reference's own kit under `exercises/session-12/` |
| D7 | **Three** tools, including `validate_estimate` |
| D11 | Judge/compression model = **`gpt-4o-mini`** (`0.15` / `0.60`, already in `MODEL_COSTS`). Note: `gpt-4-mini` is not an OpenAI model id and is not in the table — `gpt-4o-mini` is the cheap priced one; `gpt-4.1-mini` would need its own pricing entry |
| D3 | **Add `estimated_hours` to `RetrievedChunk`**, populated from the chunk metadata; public field on `/v1/retrieval/search` |
| D4 | **Filters carry the year window**: `sectors` + `component_type` + `year_min` + `year_max` |
| D12 | **Split into four specs**: `020` gate+augmentation, `021` expansion+toggles, `022` agent, `023` UI |
| D- | The **billed live run is authorized** once the suite is green |

**No open questions.** The plan is complete and waiting for approval.

**Spec files are written only after approval** (your instruction). One file exists
today and is the exception you asked for: `specs/020-session-11-live-generation-quality.md`
was created to carry the deferred-synthesis note into a spec. It is a **Draft
placeholder**; on approval it is re-scoped down to gate + augmentation, and `021`,
`022`, `023` are created alongside it. Nothing is duplicated and no behaviour is
claimed by a spec that has no code behind it.

**Every one of `021`, `022`, `023` repeats the deferred-synthesis note** (a
`Follow-ups → DEFERRED` block pointing at `AGENTS.md` gotcha 89 and §13 here), so a
reader who opens any single spec still learns that `task_hours` + contradiction
synthesis come first in the `session_12_live` plan.

---

## 12. Non-goals (explicitly out of scope)

- `origin/session_12_live` behaviour beyond naming: the two-phase `/v1/estimate/agent/*`
  routers, `app/domain/agent_estimation.py`, `app/domain/schemas/agent_trace.py`,
  `app/generation/rag/agent_retrieval.py`.
- `session_13` … `session_17_live`.
- The multi-index substrate: three chunk tables, migration `0004`, collection
  routing, query transform, temporal decay, `/v1/retrieval/advanced-search`.
- Migration `0005` / `halfvec` / `task_hours` / `data/task_corpus_contradictions.json`
  (D5).
- Any change to `GroundedEstimate`, `EstimatedTask`, `EstimatedModule`, or the
  `from-transcript` response shape.
- Authentication, rate limiting, Redis-backed idempotency, a Rails UI.
- `estimator-web/` — not evidence for anything.
- Reference numbers presented as ours: contingency `0.15`, the 20 000-hour ceiling,
  the 0.6 distance knob, `top_k = 5`.

---

## 13. Deferred and sequenced: `task_hours` + contradiction synthesis

**Decision (2026-11-21): not in this session.** It is a precondition of
`session_12_live`, not of Session 12. Recorded in three durable places so the next
plan cannot miss it:

- `AGENTS.md` gotcha 89 (contradiction synthesis is deliberately not built, and
  `session_12_live` needs it);
- `specs/020-session-11-live-generation-quality.md`, "Follow-ups → DEFERRED", with
  the four ordered steps and the warning not to half-port it;
- this section.

**Why it is deferred here.** This session's agent calls only `search_budgets`,
`calculate_estimate` and `validate_estimate`. None reads an hour range, so
synthesis would be code with no caller — and the reference's own session-12 branch
has none either.

**Why it cannot be deferred there.** `session_12_live`'s phase-2 `/hours` imports
`task_hours.estimate_all` (`app/domain/agent_estimation.py`), and the reference's
`task_hours.py` imports `quality.synthesis.synthesize_range`. So the branch needs
**both**, plus the 20 095-line `data/task_corpus.json` whose `historical_task`
chunks they search.

**Sequence for the next plan — this order, first:**

1. `data/task_corpus.json` + a `historical_task` chunk type + its ingestion path.
2. `task_hours.py` (`compose_task_search_text`, `_consensus` /
   `distance_weighted_consensus`, `estimate_one`, `estimate_all`).
3. `quality/synthesis.py` + `HourRange` (contradiction threshold on the
   coefficient of variation).
4. Only then the two-phase `/structure` + `/hours` route.

It is the most time-consuming item in that branch and every later phase depends on
its chunk type and corpus, so it goes first. Estimated +2–3 days on top of this
plan's Group A.

---

## Appendix — reference inventory for this plan

**`origin/session_11_live` @ `9f41307`** (Group A), 34 files, +2278/−18:

| Artifact | Lines | Bucket |
| --- | --- | --- |
| `quality/hallucination.py` | 243 | core |
| `quality/synthesis.py` | 106 | core (deferred) |
| `quality/augmentation.py` | 73 | core |
| `quality/__init__.py` | 18 | core |
| `index_service.py` | 89 | core |
| `task_hours.py` | +15 / 232 total | core (deferred) |
| `api/routers/corpus_index.py` | 155 | core |
| `api/config.py` | +17 / 233 | infra |
| `foundation/llm/runtime_config.py` | +47 / 336 | infra |
| `alembic/versions/0005_…` | 58 | infra (not ported) |
| `schemas.py` | +176 | core |
| `estimator.py` | +34/−1 | core |
| `store/repository.py` | +36/−2 | core |
| `main.py` | +2 | infra |
| `config.py`, `dependencies.py` | +32, +11 | infra |
| tests (`test_hallucination` 122, `test_synthesis` 55, `test_augmentation` 51, `test_index_service` 91, `test_corpus_index` 194, plus adjustments) | ~530 | eval |
| `data/task_corpus_contradictions.json`, `scripts/build_contradictions_s11.py` | 70, 50 | eval (deferred) |

**`origin/session_12` @ `492d467`** (Group B), 16 files, +1787/−1 — full table in
`MISSING-session12.md`'s appendix; the three modules are 741 lines, the CLI 170,
the kit 527, the tests 306.

Both D2 slices exclude `estimator-web/`. Neither freezes `session_12_live`.

### Appendix B — the `[tool.mutmut]` edit this plan makes

Added beside the Session-10 block in `pyproject.toml` (`:100-123`), as a **second
configuration** driven by `scripts/mutation_s12.ps1` (mutmut reads one `[tool.mutmut]`
block, so the script swaps `source_paths` between runs, exactly as
`scripts/mutation_s10.ps1` already documents its own targets):

```toml
# Session 12 mutation testing (scripts/mutation_s12.ps1). Mutates the decision
# logic only: the agent's cost arithmetic and every validate_estimate branch,
# the loop's stop conditions and call_id echo, the gate's anchor comparison,
# and the runtime-config resolution order.
source_paths = [
    "app/generation/agentic/agent_tools.py",
    "app/generation/agentic/agent_loop.py",
    "app/generation/rag/quality/hallucination.py",
    "app/runtime_config.py",
]
pytest_add_cli_args_test_selection = [
    "tests/test_agent_tools.py",
    "tests/test_agent_decisions.py",
    "tests/test_agent_loop.py",
    "tests/test_agent_schemas.py",
    "tests/test_rag_hallucination.py",
    "tests/test_runtime_config.py",
]
also_copy = ["alembic.ini", "alembic", "app", "data", "evals", "scripts",
             "examples", "exercises"]
debug = true
```

`exercises` is the only addition to `also_copy`; without it the CLI test cannot
import the sample transcripts and every mutant in `agent_loop` would read as
unmapped. The gate itself lives in `scripts/mutation_s12.ps1`, which writes
`var/mutation_s12_report.txt` and exits 5 below the mapped threshold — the same
contract as `scripts/mutation_s10.ps1`.
