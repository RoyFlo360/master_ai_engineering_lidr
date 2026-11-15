# Session 11 plan — verifiable line-level citations + RAGAS generation baseline

- **Status:** DRAFT — all seven decisions are settled (§2); the plan itself is
  awaiting your approval. No code, test, prompt, spec or doc has been changed. The
  only files touched so far are `docs/instrucctions-missing/MISSING-session11.md`
  (the gap analysis) and this plan.
- **Sources:** `docs/instrucctions-missing/instructions_session11.md` (the brief,
  now complete) and `docs/instrucctions-missing/MISSING-session11.md` (the gap
  analysis).
- **Baseline:** branch `session-11-2026-09`, HEAD `cc10a12`, tree clean,
  `uv run pytest -q` → **898 passed, 24 skipped, 3 warnings in 28.33s**
  (2026-11-15; the skips are the `postgres`-marked tests).
- **Reference freeze:** `origin/session_11` (`3292744 solved pre exercise session
  11`, 2026-06-27) **only**. Per your instruction, `session_11_live`
  (`9f41307` / code in `8695e8b`) is **out of scope for this session** and no item
  from it appears in this plan. `estimator-web/` is ignored throughout.

---

## 1. What the brief asks for, in this repo's terms

| Brief item | What it becomes here |
| --- | --- |
| §1.1 per-line `SourceReference` + `grounded` | `EstimatedTask` gains `grounded`, `sources[]` and loses the mandatory hour |
| §1.2 per-line attribution prompt | rewrite `app/prompts/rag_grounded_estimation/v1/system.j2` + `user.j2` |
| §1.3 `verify_citations` → `CitationReport` | new verifier in `app/generation/rag/validation.py`; the chain uses it |
| §1.3 "log with structlog, correlated by `request_id`" | `orchestrator.py` logs one `citation_report` event per run |
| §2.1 extend the Session-10 golden set with `ground_truth` | `evals/golden_generation_s11.json` (Q1–Q5 + transcripts + corpus-derived references) |
| §2.2 RAGAS, four metrics, OpenAI judge + `text-embedding-3-small` | `scripts/eval_generation_s11.py` (collect) + `scripts/score_ragas_s11.py` (score, isolated venv) |
| §2.3 metrics table (5 rows + average) | printed by the scorer, pasted into the session report |
| Deliverable: `Session_11_REPORT.md` | one root-level report (see Q1): table + live citation report + the 2–3 sentence note |
| Acceptance criteria | mapped one-to-one to tests in §6 |

The brief's sample models (`EstimateLineItem{component, hours, rationale}`,
`SourceReference{chunk_id: str, document_id: str}`) are explicitly
"adapt to your current model". §3 records every adaptation and why.

---

## 2. What the brief settles, and what is still ours to decide

Resolved by the brief:

| # | Question | Answer |
| --- | --- | --- |
| R1 | Scope | **Part 1 + Part 2 only.** No augmentation, no hallucination gate, no synthesis, no corpus-expansion endpoints, no migration 0005, no runtime toggles, no `--gate/--monitor` harness. Those are live-session material and you excluded them. |
| R2 | Language | Code, names, comments, logs, string literals, prompts: **English**. Golden-set prose also English (Q4). |
| R3 | Retry policy | Keep the existing one corrective retry, then 502. The brief does not change it; it only changes what the feedback names. |
| R4 | Logging | `structlog`, keyed by `request_id` (the existing idempotency-key prefix when present). |
| R5 | Evaluation set | The five Session-10 queries (`evals/golden_retrieval.json` Q1–Q5), re-labelled with `ground_truth` and a transcript each. |

Answered on 2026-11-15 (the answers that change the plan are folded in below):

| # | Question | Decision |
| --- | --- | --- |
| Q1 | Report filename | **`session11_report.md`** at the repo root |
| Q2 | RAGAS runtime | **project `dev` group, and the langchain bump is taken.** `ragas>=0.4` + `datasets>=2.19` added there; `langchain-core` moves 1.7.0 → 1.8.0 in `uv.lock`. Every installed langchain pin accepts `<2.0.0` (`langchain-experimental 0.4.2` wants `>=1.4.0`, `langchain-openai 1.7.2` wants `>=1.6.10`, `langchain-text-splitters 1.1.3` wants `>=1.4.7`), so the bump is in range rather than breaking. The bump lands in **Phase 0**, not Phase 7, so a surprise surfaces before any feature work. Separately, ragas 0.4.x hard-imports `langchain_community.chat_models.vertexai`, which is **absent** from our `langchain-community 0.4.2`, so a ~15-line stub shim stays mandatory in the scorer. |
| Q3 | `chunk_id` / `document_id` types | **`int`** — both are database integers (`chunks.id BIGINT`, `chunks.document_id BIGINT`); the repo has no UUID identifiers |
| Q4 | Golden-set prose | **English golden set.** The RAG corpus is English-only (0 Spanish markers in `data/budgets_sample.json`); `data/seed/budgets/*.json` is Spanish but is the Session-7 ingestion corpus with a different schema (`phases`/`total_amount`, no components or hours) and is never embedded for retrieval. So `ground_truth`, `transcript` and `note` are all English, and every figure quoted in `ground_truth` is copied from the corpus. |
| Q5 | Live corpus | **`data/budgets_sample.json`** (option a), ingested with `scripts/query_examples.py` — the same corpus `origin/session_11` names in `evals/golden_generation_s11.json` (`"corpus": "data/budgets_sample.json"`) and uses in `scripts/eval_ragas_s11.py` |
| Q6 | Verifier replacement | **Option a.** `verify_citations` replaces `check_citations` at both orchestrator call sites (`orchestrator.py:115,144`); `CitationCheck` and `strip_unknown` are deleted; the four affected tests are rewritten against the new report. One verifier, one source of truth. |
| Q7 | `citation_report` surface | **Option a.** Added to `POST /v1/estimate/from-transcript`'s response, so a caller can see whether the citations held without reading logs. Also logged by `request_id`. |

---

## 3. Conflicts and discrepancies found while reading the brief

Each one is a place where the brief and this repository disagree. The plan's
recommendation is stated; none of these is silently absorbed.

### 3.1 The brief says "Responses API (`client.responses.parse`)" — we use Instructor

The brief: *"The generator continues to use the Responses API (`client.responses.parse`)
with strict `text.format`."* Our chain calls
`LLMWrapper.complete_structured` (Instructor over LiteLLM, `instructor.from_litellm`),
one call per request, `max_retries=6`
(`app/services/llm_wrapper.py:227-250`). There is no `responses.parse` anywhere in
this repo.

**Recommendation: keep Instructor.** It is the shape the brief says to adapt, it
already produces `GroundedEstimate`, and swapping to the Responses API would be a
second provider path with no Session-11 benefit. Record it as a deliberate
difference in the spec (§7).

**Consequence to know:** a schema validator that the model violates is retried by
Instructor up to 6 times, and each attempt is billed. Phase 1 therefore also
decides whether the generation call keeps `max_retries=6` (see D6 in §5).

### 3.2 `chunk_id: str` vs our `int`

The brief's snippet types `chunk_id` and `document_id` as `str`. Ours are `int`
everywhere: `RetrievedChunk.chunk_id` (`app/generation/rag/retrieval/schemas.py:29`),
`Citation.chunk_id` (`app/generation/rag/schemas.py:95`), `check_citations(...,
allowed_ids: set[int])`. The reference needed strings because three chunk tables
have overlapping integer sequences; we have one table.

**Decided (Q3): `int`.** It keeps `SourceReference` consistent with
`Citation`, keeps the verifier's signature `set[int]`, and avoids a cast at the
one boundary that matters (`sources_of`). If you prefer to match the brief
literally, the change is mechanical but touches the assembler, the verifier, the
prompts and every fixture — say so and it becomes a one-line plan edit.

### 3.3 `component` / `hours` / `rationale` vs `name` / `estimated_hours`

The brief's `EstimateLineItem` has `component`, `hours: float`, `rationale`.
Ours is `EstimatedTask{name, estimated_hours: int}` nested inside
`EstimatedModule{name, tasks, estimated_hours}`.

**Recommendation:** keep `name` (a rename would churn every fixture and the public
response for no gain), make `estimated_hours: int | None` (None = no hours, which
the brief requires for an ungrounded line), and **add** `rationale: str | None`.
`rationale` is the only field with no counterpart and it earns its place: it is
where an ungrounded line says *what is missing* instead of inventing hours.

### 3.4 Hours vs engineer-days

The reference's Session-11 pre-work uses engineer-days (8 h/day). Our estimate is
in hours end to end, our clients display hours, and the corpus records
`estimated_hours`.

**Recommendation: stay in hours.** No conversion anywhere. The brief does not
mention engineer-days; the gap analysis's D2 recommendation (keep hours) stands.

### 3.5 "The corpus may be in Spanish" — ours is English

`data/budgets_sample.json` is English (verified in `session10_report.md` §1 and in
`MISSING-session10.md` C1). The brief allows Spanish *prose* in notes and the
golden set; it does not require a Spanish corpus.

**Recommendation:** English transcripts and English `ground_truth`, matching the
corpus and the queries, so a RAGAS judge is not penalising a translation gap. The
report prose stays English per `rules/documentation.md`. Decided in Q4.

### 3.6 RAGAS on Python 3.14 — resolvable, and the langchain bump is in range

Measured today with `uv pip install --dry-run --python .venv\Scripts\python.exe "ragas>=0.2"`:

```
Would install 16 packages
 + ragas==0.4.4
 + datasets==5.2.0
 + langchain==1.5.0
 + langgraph==1.2.22
 - langchain-core==1.7.0
 + langchain-core==1.8.0
Would uninstall 2 packages
```

So ragas **resolves** on Python 3.14 and would bump `langchain-core` 1.7.0 →
1.8.0. Every installed langchain package accepts that range (checked against
`importlib.metadata` on 2026-11-15), so the bump is not expected to break the
chunking lab — `uv run pytest -q` after the install is the proof, and it is a
Phase-7 gate rather than an act of faith.

The **real** ragas obstacle is separate and confirmed: ragas 0.4.x imports
`langchain_community.chat_models.vertexai` at module load, and that module is
**absent** from our `langchain-community 0.4.2`
(`ModuleNotFoundError`, checked today). A stub-module shim before the ragas import
is therefore mandatory — the reference's `score_ragas_s11.py` does exactly this,
and it is the one part of that file worth reusing.

**Decided (Q2):** `ragas` + `datasets` go in the project's `dev` dependency group and
`langchain-core` is upgraded to 1.8.0 with them; the scorer installs the vertexai
shim first. One venv, one CLI, no `.ragas-venv/`. The two-step collector/scorer
split is kept only because the collector runs the real pipeline (which must not
import ragas at all). The upgrade is taken in **Phase 0** so `uv run pytest -q`
proves the chunking lab still passes before any Session-11 code exists.

### 3.7 The brief's "5 queries you created in Session 10" have no transcripts

`evals/golden_retrieval.json` holds `query` (a one-sentence description) and
`relevant_budget_ids`. The generation chain starts at a **transcript**
(`reformulate → retrieve → …`), and `POST /v1/estimate/from-transcript` rejects
anything under 100 characters.

**Recommendation:** extend the set into `evals/golden_generation_s11.json` with,
per query: `id`, `query`, `transcript` (a realistic 1,000–1,500-character client
brief in English, consistent with the existing query), `relevant_budget_ids`
(copied from the retrieval set, not re-authored), and `ground_truth` (a reference
estimate whose component ids and hour figures all exist in
`data/budgets_sample.json`). A test asserts the ids/labels still match
`golden_retrieval.json`, so the two sets cannot drift.

### 3.8 `strip_unknown` has no production caller

`strip_unknown` (`validation.py:97`) is referenced only by
`tests/test_grounded_estimate.py`. Once `verify_citations` reports dangling ids,
the non-retrying alternative is redundant.

**Recommendation:** delete `strip_unknown` and `CitationCheck`, make
`verify_citations` the single verifier, and rewrite the four affected tests
against it. Recorded as D5 in §5 so you can veto it.

---

## 4. The contract this plan creates

### 4.1 Schema (`app/generation/rag/schemas.py`)

```python
class SourceReference(BaseModel):
    chunk_id: int          # RetrievedChunk.chunk_id — the <source id> attribute
    document_id: int       # RetrievedChunk.document_id — the <source document_id> attribute
    evidence: str          # verbatim span copied from that source

class EstimatedTask(BaseModel):
    name: str
    estimated_hours: int | None = None      # None iff grounded is False
    rationale: str | None = None            # NEW: why this line is sized (or what is missing)
    grounded: bool = False                  # NEW
    sources: list[SourceReference] = []     # NEW: non-empty iff grounded

    # validator (the brief's "integrity rule"):
    #   grounded=True  and sources == []            -> error
    #   grounded=False and sources != []            -> error
    #   grounded=False and estimated_hours is not None -> error
```

`EstimatedModule` and `GroundedEstimate` keep their shape. The estimate-level
`citations: list[Citation]` **stays** (default empty): the verifier checks both
levels, as the reference does, and the public response shape does not lose a
field. The prompt stops *requiring* it, so the model is not asked to write the
same evidence twice.

### 4.2 Verifier (`app/generation/rag/validation.py`)

```python
class LineCitation(BaseModel):
    module: str
    component: str
    status: Literal["grounded", "dangling", "insufficient"]
    cited_chunk_ids: list[int]
    dangling_chunk_ids: list[int]

class CitationReport(BaseModel):
    total_lines: int
    grounded_lines: int
    dangling_lines: int
    insufficient_lines: int
    verified_citations: int
    dangling_citations: list[int]     # sorted, de-duplicated, both levels
    lines: list[LineCitation]
    @property
    def has_dangling(self) -> bool

def verify_citations(estimate: GroundedEstimate, retrieved_chunk_ids: set[int]) -> CitationReport
```

Semantics, in order: a line with `grounded=False` is `insufficient`; a grounded
line citing at least one id outside the set is `dangling`; otherwise `grounded`.
The estimate-level `citations` are checked too — a fabricated id must not be able
to hide by moving up a level.

### 4.3 Context block (`app/generation/rag/context_assembler.py`)

- `_BLOCK_TEMPLATE` gains `document_id="{document_id}"` next to `id`, `budget`,
  `sector`, `year`. Attribute set and order stay fixed so the block shape does not
  depend on corpus data.
- New `included_chunks(chunks, max_tokens) -> list[RetrievedChunk]` exposing the
  same inclusion decision `assemble`/`sources_of` already share. RAGAS `contexts`
  must be the chunks **in the prompt**, not the retrieved list — one decision,
  three consumers (gotcha 84).

### 4.4 Chain (`app/generation/rag/orchestrator.py`)

Steps 6 and 6′ become:

1. `report = verify_citations(estimate, allowed_ids)`
2. `log.info("citation_report", request_id=…, total_lines=…, grounded_lines=…,
   dangling_lines=…, insufficient_lines=…, verified_citations=…,
   dangling_citations=…)`
3. if `report.has_dangling`: one retry naming `report.dangling_citations`, re-verify,
   and on a second failure raise `CitationValidationError` (502, unchanged).

`EstimateFromTranscriptResponse` gains `citation_report: CitationReport`, so the
acceptance criterion is observable over HTTP and the session report can quote a
real run instead of a fixture. Additive field; idempotency replay carries it.

### 4.5 Prompt (`app/prompts/rag_grounded_estimation/v1/{system,user}.j2`)

System prompt rules become:

- Every line either cites evidence or is explicitly unsupported. `grounded=true`
  requires ≥1 source entry: `chunk_id` (the `id` attribute), `document_id` (the
  `document_id` attribute), `evidence` (a **verbatim** span, not a paraphrase).
- `grounded=false` ⇒ no sources, `estimated_hours: null`, and a `rationale` naming
  what is missing. Never estimate hours by eye.
- Only ids that literally appear in `<sources>` may be cited.
- `total_hours` = sum of the grounded lines' hours; a module total = the sum of its
  grounded tasks.

`user.j2`'s retry block names the dangling ids and repeats the per-line rule.

No prompt text is built in Python (`rules/development.md` "prompt law"); the new
fields travel through the model, not through f-strings.

### 4.6 Routes

No new endpoints. `/v1/estimate/stages/generate` keeps its documented posture
(it does **not** validate citations — AGENTS.md); `/stages/assemble` response is
unchanged.

---

## 5. Decisions still needed inside the plan

| # | Decision | Options | Recommendation |
| --- | --- | --- | --- |
| D5 | Verifier replacement | (a) `verify_citations` replaces `check_citations` at both orchestrator call sites; delete `CitationCheck` and `strip_unknown` · (b) keep as shims | **(a)**, decided — `check_citations` has two production callers, `strip_unknown` only tests |
| D6 | Instructor retries on the generation call | (a) leave `max_retries=6` · (b) pass `max_retries=2` for this call | **(b)**, measured in Phase 1: a schema violation should not cost six billed attempts |
| D7 | `citation_report` in the HTTP response | (a) add to `from-transcript` · (b) log only | **(a)** — the report must be demonstrable, and it is additive |
| D8 | `rationale` field | (a) add optional · (b) omit | **(a)** — it is the only place an ungrounded line can say what is missing |
| D9 | Specs | (a) one spec 018 · (b) 018 citations + 019 RAGAS | **(b)** — two independently verifiable deliverables |

---

## 6. How the work is executed (TDD, in parallel)

This session is implemented test-first, by two teams working in sequence, with the
architect (me) holding the contract:

1. **QA first.** Two senior QA agents specialised in RAG write the failing tests for
   the whole contract in §4 — schema validators, assembler, prompt, verifier, chain,
   routes, golden set, RAGAS scripts, Streamlit helpers. They may **not** touch
   `app/`, `app/prompts/`, `scripts/` or `evals/`. Their output is a red suite.
2. **Backend second.** Two senior AI backend agents implement until those tests
   pass. They may **not** weaken, skip or rewrite a QA test to make it green; if a
   test encodes the wrong contract, it escalates to the architect, who decides and
   records the decision here.
3. **File ownership is disjoint** so the two agents on each team never collide.
4. **The definition of done is the suite**, not a passing demo: `uv run pytest -q`
   green, then the manual Streamlit check in Phase 5.

Ownership map:

| Owner | Files |
| --- | --- |
| QA-1 | `tests/test_estimate_line_schema.py`, `tests/test_rag_context_assembler.py`, `tests/test_rag_grounded_prompt.py`, `tests/test_rag_citations_v11.py` |
| QA-2 | `tests/test_estimate_transcript_route.py`, `tests/test_grounded_estimate.py`, `tests/test_golden_generation_set.py`, `tests/test_ragas_scripts.py`, `tests/test_streamlit_rag_tab.py` |
| BE-1 | `app/generation/rag/schemas.py`, `validation.py`, `context_assembler.py`, `orchestrator.py`, `estimate_router.py`, `app/prompts/rag_grounded_estimation/v1/*.j2` |
| BE-2 | `evals/golden_generation_s11.json`, `scripts/eval_generation_s11.py`, `scripts/score_ragas_s11.py`, `pyproject.toml`, `streamlit_rag_tab.py` |
| Architect | `specs/018`, `specs/019`, `streamlit_app_loader.py`, the report, docs, close-out |

---

## 7. Phases

> Each phase ends with `uv run pytest -q` green. Verification lines name the
> command and the observable result.

### Phase 0 — Dependencies, specs and baseline (0.5 day)

- Add `ragas>=0.4` and `datasets>=2.19` to `[dependency-groups] dev`; `uv sync`
  (this is the `langchain-core` 1.7.0 → 1.8.0 bump).
- **Gate the bump before anything else:** `uv run pytest -q` must still show 898
  passed, 24 skipped. If the chunking lab regresses, stop and report — do not
  paper over it with a pin.
- `specs/018-session-11-verifiable-citations.md` (Draft): schema, verifier,
  prompt, retry, response field, acceptance criteria.
- `specs/019-session-11-ragas-baseline.md` (Draft): golden set, collector/scorer
  split, metric definitions, the dependency and the vertexai stub, how the table is
  produced.
- Record the post-bump baseline in spec 019.
- **Verify:** `uv run pytest -q` → 898 passed, 24 skipped (or a documented, explained
  delta), `uv lock --check` clean.

### Phase 1 — Schema and integrity rules (0.5 day)

- `schemas.py`: `SourceReference`, `EstimatedTask.{estimated_hours→int|None,
  rationale, grounded, sources}`, the validator, `MAX_EVIDENCE_CHARS`.
- `estimator.unavailable_estimate()` still valid (no modules).
- Update the two fixture builders: `tests/test_grounded_estimate.py:110`,
  `tests/test_estimate_transcript_route.py:119`.
- New `tests/test_estimate_line_schema.py`: grounded without sources rejected;
  ungrounded with sources rejected; ungrounded with hours rejected; a valid
  grounded line round-trips; `grounded=false` + null hours + rationale accepted.
- Decide D6 (retry count) here and pin it in a test.
- **Verify:** `uv run pytest -q tests/test_estimate_line_schema.py tests/test_grounded_estimate.py tests/test_estimate_transcript_route.py`.

### Phase 2 — Context block and prompt (0.5 day)

- `context_assembler.py`: `document_id` attribute; `included_chunks()`.
- `system.j2` / `user.j2`: the §4.5 rules.
- Tests: `tests/test_rag_context_assembler.py` asserting the attribute is present
  and anchored, ids unchanged, and `included_chunks` == the set `sources_of`
  returns; `tests/test_rag_grounded_prompt.py` asserting the instructions mention
  `grounded`, `sources`, `evidence`, `document_id`, the verbatim requirement and
  the no-hours rule — assertions scoped to the instructions, not to interpolated
  data.
- **Verify:** the two test files plus the existing assembler/route tests.

### Phase 3 — Verifier (0.5 day)

- `validation.py`: `LineCitation`, `CitationReport`, `verify_citations`; delete
  `CitationCheck`/`check_citations`/`strip_unknown` per D5.
- `tests/test_rag_citations_v11.py`, porting the reference's cases to our schema:
  all valid; dangling line citation; dangling estimate-level citation;
  insufficient line; empty retrieval flags every cited id; counts add up
  (`total = grounded + dangling + insufficient`); duplicate ids de-duplicated.
- **Verify:** `uv run pytest -q tests/test_rag_citations_v11.py`.

### Phase 4 — Chain integration + response field (0.25 day)

- `orchestrator.py`: verify → log → retry naming `dangling_citations` → 502.
- `EstimateFromTranscriptResponse.citation_report` (D7).
- Tests: retry still happens exactly once; a second failure is a 502 with no
  provider text; the response carries the report; an ungrounded line appears as
  `insufficient`; a planted id appears as `dangling`.
- **Verify:** `uv run pytest -q tests/test_estimate_transcript_route.py tests/test_grounded_estimate.py`.

### Phase 5 — Streamlit manual-test surface (0.5 day)

**Added on request.** The point is to *see* the feature: paste a transcript, read a
per-line estimate with its citations, and read the citation report — before the
RAGAS numbers exist.

- New module `streamlit_rag_tab.py` (importable, no widget code at import time):
  - pure helpers — `build_request_payload(transcript, *, top_k, search_mode, rerank,
    idempotency_key)` and `summarise_report(report) -> dict` — so they are testable
    without executing the page;
  - `render_rag_tab(client)` rendering the tab body.
- `streamlit_app_loader.py` gains a third tab, **"Grounded RAG (line citations)"**,
  calling `/v1/estimate/from-transcript`. Chat-style history in
  `st.session_state` (`rag_messages`), one user bubble + one assistant bubble per
  turn; the endpoint is stateless, so each turn posts independently.
- What the tab must show, per response:
  - `estimate.summary`, `total_hours`, `confidence_pct`, `grounded`;
  - a module → task table: name, `estimated_hours` (or `—` when null), a
    grounded/no-evidence badge, and `rationale`;
  - the per-line sources: `chunk_id`, `document_id`, `evidence` (quoted);
  - **the citation report**: `total_lines`, `grounded_lines`, `dangling_lines`,
    `insufficient_lines`, `verified_citations`, `dangling_citations`, plus the
    per-line status table — this is the acceptance criterion made visible;
  - an expander with the retrieved chunks and their distances.
- Sidebar controls for `top_k`, `search_mode`, `rerank`, and an idempotency-key
  toggle; errors (422/500/502) render as `st.error` with status + body.
- **Verify:** `uv run python -m py_compile streamlit_rag_tab.py streamlit_app_loader.py`;
  `uv run pytest -q tests/test_streamlit_rag_tab.py`;
  then `uv run streamlit run streamlit_app_loader.py` against the running API and a
  pasted transcript — the table, the sources and a non-empty citation report render.

### Phase 6 — Offline acceptance demo (0.25 day)

- `scripts/demo_verify_citations_s11.py`:
  - `--offline`: a fixture estimate with one real id, one planted id (e.g.
    `999999`) and one `grounded=false` line; prints the three-criterion table and
    `ACCEPTANCE: PASS/FAIL`, exit code matching.
  - `--live`: runs the real chain for a transcript from the golden set, prints the
    real `CitationReport` (this is what goes into the session report).
- **Verify:** `uv run python scripts/demo_verify_citations_s11.py --offline`
  exits 0 and prints the planted id as `dangling`; the suite still green.

### Phase 7 — Golden generation set (0.5 day)

- `evals/golden_generation_s11.json`: Q1–Q5 with `query`, `transcript`,
  `relevant_budget_ids`, `ground_truth`, `note`.
- `ground_truth` is **corpus-derived**: every component id and hour figure quoted
  must exist in `data/budgets_sample.json`.
- `tests/test_golden_generation_set.py`: five items; ids match
  `golden_retrieval.json`; `relevant_budget_ids` match; every budget id exists in
  the corpus; every `XXXX-000` component id quoted in `ground_truth` exists in
  that budget; transcripts ≥ 100 chars (the route's bound).
- **Verify:** `uv run pytest -q tests/test_golden_generation_set.py`.

### Phase 8 — RAGAS: spike, collector, scorer (1–1.5 days)

- **Spike (first, before writing the scorer):** import ragas behind the vertexai
  stub and run a one-sample `evaluate` to lock the API
  (`EvaluationDataset`/`SingleTurnSample`, `user_input` vs `question`). Record the
  resolved versions in spec 019.
- `scripts/eval_generation_s11.py --collect-only out.json` (project venv, no
  ragas): for each golden item run reformulate → retrieve (permissive
  `distance_threshold` so RAGAS grades generation, not the soft-fail gate) →
  `included_chunks` → `generate_estimate` → `verify_citations`; record
  `question`, `answer` (rendered text), `contexts` (the prompt's chunk contents),
  `ground_truth`, plus the citation report and latency.
- `scripts/score_ragas_s11.py` (imports ragas only, after the vertexai stub): the
  four metrics, judge model from a flag (default an OpenAI model,
  `text-embedding-3-small`), prints the markdown table and writes JSON + a
  markdown snippet.
- **Verify:** the collector writes five samples against a live stack; the scorer
  prints five rows + `average`; both artefacts are kept under `var/` (gitignored).

### Phase 9 — Report, docs, close-out (0.5 day)

- Session report (`session11_report.md`): RAGAS table (verbatim), the live citation
  verification table from Phase 6, and the 2–3 sentence note on the most
  concerning results. No number in it may be hand-adjusted.
- `README.md` (§ grounded estimation: per-line citations, new response field, the
  new Streamlit tab), `AGENTS.md` (endpoint line, flow table, the Streamlit client
  description, a new gotcha for "per-line `grounded` is evidence-level; the
  estimate-level flag is context-level" and one for the ragas vertexai stub),
  `docs/architecture.md`, `docs/data-flows.md`, `specs/README.md` index, spec
  statuses → Implemented with the real evidence.
- **Verify:** `uv run pytest -q tests/test_docs_links.py` and the full suite.

**Estimate:** 5–6 days, of which Phase 8 is 1–1.5 and carries the only real
unknown (ragas' API/version behaviour). Phase 0 carries the dependency risk.

---

## 8. Acceptance criteria → evidence

| Brief criterion | Where it is proven |
| --- | --- |
| Every `grounded=true` line cites ≥1 real retrieved source | schema validator (Phase 1) + `verify_citations` (Phase 3) + prompt rule test (Phase 2) |
| The verifier detects a planted dangling citation | `scripts/demo_verify_citations_s11.py --offline` prints `dangling` + `ACCEPTANCE: PASS`; unit test in Phase 3 |
| Lines without evidence are flagged, never given invented hours | validator rejects `grounded=false` + hours; report counts them `insufficient`; phase-3 test |
| RAGAS returns the four metrics for five queries + average | Phase 8 scorer output, pasted into the report |
| The feature is manually verifiable in the UI | Phase 5: the Streamlit tab renders the per-line table, the sources and a non-empty citation report for a pasted transcript |

---

## 9. Deliberate differences — do not converge

| # | Ours | Reference / brief | Why |
| --- | --- | --- | --- |
| 1 | Instructor via `complete_structured` | Responses API `responses.parse` | Single provider path; the brief says adapt |
| 2 | `estimated_hours` (int, hours) | `engineer_days` (8h/day) | Our contract, clients and corpus speak hours |
| 3 | One `chunks` table, `int` ids | Three collections, `str` ids | We never ported the multi-index split (Q3) |
| 4 | `name` / `estimated_hours` field names | `component` / `hours` | Renaming churns every fixture and the public response |
| 5 | Estimate-level `citations` kept | Coarse list retained too | Additive; verifier checks both levels |
| 6 | No auth / rate limit on `/v1/estimate/*` | `X-API-Key` + limiter | Documented posture of this repo |
| 7 | One corrective retry then 502 | Same | Unchanged from Session 10 |
| 8 | Stage routes never validate citations | `/generate` returns a citation report | AGENTS.md: stages inspect one step, the chain owns policy |

---

## 10. Risks

1. **RAGAS on Python 3.14 is resolved but not yet executed.** `ragas==0.4.4` and
   `datasets==5.2.0` resolve; a runtime smoke test is the first Phase-8 task. If it
   fails, fallback is a 3.12 venv (`uv venv --python 3.12`), which changes only
   how the scorer is invoked.
2. **ragas upgrades `langchain-core` 1.7.0 → 1.8.0 and adds `langchain` +
   `langgraph`.** Every pin accepts the range, but the upgrade is taken in Phase 0
   precisely so a regression is found before four days of feature work sit on top
   of it. The vertexai stub is a separate, mandatory workaround.
3. **Schema validation + Instructor retries can multiply cost.** Six attempts on a
   non-conforming model output is 6 billed calls (D6).
4. **The ground truth is authored, not measured.** Every quoted id and hour must be
   checked against the corpus by a test, or the RAGAS `context_recall` number is
   graded against an opinion.
5. **`contexts` must be the prompt's chunks, not the retrieved list.** If the two
   diverge, `context_precision` grades chunks the generator never saw. Phase 2's
   `included_chunks` is the single decision point.
6. **Live prerequisites.** The numbers need a running Postgres with the 17-budget
   corpus ingested and both `OPENAI_API_KEY` (embeddings/judge) and a chat key.
   `docker compose ps` returned nothing today, so this is confirmed before Phase 7
   (Q5).
7. **The five transcripts are new prose.** If a transcript drifts from its query,
   retrieval quality changes and the RAGAS row measures the transcript, not the
   pipeline. The Phase-7 test pins ids and labels, not prose quality.
8. **A per-line `grounded` flag is a stronger contract than the model may honour on
   a cheap model.** Phase 6's `--live` run and the Phase-5 Streamlit tab are the
   early warning; if the model returns ungrounded lines with hours, the prompt (not
   the validator) is the thing to fix first.
9. **The Streamlit tab is a client, not a second implementation.** It must render
   whatever the API returns and recompute nothing — a badge derived in the UI would
   be a second, untested definition of "dangling".

---

## 11. Decisions resolved (no open questions)

None. All seven were answered on 2026-11-15 and are folded in: Q1
`session11_report.md`; Q2 project `dev` group **and** the `langchain-core` 1.8.0
upgrade, taken in Phase 0; Q3 `int`; Q4 English golden set; Q5
`data/budgets_sample.json` (option a); Q6 option a — `verify_citations` replaces
`check_citations` at both call sites and `CitationCheck`/`strip_unknown` are
deleted; Q7 option a — `citation_report` in the `from-transcript` response.

The plan is complete and waiting for your approval. Nothing is implemented until
you say go.

---

## 12. Non-goals (explicitly out of scope)

- **Anything from `session_11_live`:** context augmentation, the semantic
  hallucination gate (`/stages/verify`), hour-range synthesis, `task_hours`,
  corpus-expansion endpoints (`/embeddings/index/*`), migration `0005`/halfvec,
  runtime config toggles, and the `--gate`/`--monitor` evaluation harness.
- `session_12`…`session_17_live`; `estimator-web/`.
- Multi-index collections, collection routing, query expansion/decomposition,
  temporal decay, the advanced retrieval pipeline.
- Auth, rate limiting, mutation testing, NDCG/judged-relevance retrieval metrics.
- Swapping the generator off DeepSeek; changing the embedding model; re-embedding
  the corpus.
- Any UI work.
