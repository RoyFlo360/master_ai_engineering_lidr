# 018 — Session 11: verifiable line-level citations

- **Status:** Implemented
- **Date:** 2026-11-15
- **Scope:** `app/generation/rag/schemas.py`, `validation.py`,
  `context_assembler.py`, `orchestrator.py`, `estimate_router.py`,
  `app/prompts/rag_grounded_estimation/v1/`, `scripts/demo_verify_citations_s11.py`,
  `streamlit_rag_tab.py`, `streamlit_app_loader.py`, `tests/**`
- **Supersedes / Superseded by:** — (extends spec
  [017](017-session-10-grounded-estimation.md); does not supersede it)

## Problem

The grounded-estimation chain (spec 017) verifies citations at the **estimate**
level only. `GroundedEstimate.citations` is a flat list of
`Citation{chunk_id, budget_id, claim}`, and `check_citations` answers one question:
*were all cited ids in the retrieved set?* It cannot say **which line** a citation
belongs to, so it cannot tell a reader which module or task is unsupported, and it
has no way to express "this line has no evidence" other than omitting it.

That is exactly the failure the brief names: a citation can be real while the
number beside it is invented. Referential integrity is necessary and insufficient.

## Goals

- Every estimate line carries its own sources: `chunk_id`, `document_id`, and a
  **verbatim** `evidence` span.
- Every line states `grounded: true|false`; an ungrounded line carries no sources
  and no hours, only a `rationale` saying what is missing.
- The schema enforces the integrity rule, not the prompt alone.
- `verify_citations` returns a structured `CitationReport` that separates
  grounded, dangling and insufficient lines, and is logged with `request_id`.
- The report is observable in the HTTP response, so the acceptance criterion is
  demonstrable without reading logs.
- The context block exposes `document_id`, so the model can attribute a line to a
  concrete historical budget.

## Non-goals

- The semantic hallucination judge, context augmentation, hour-range synthesis,
  `task_hours`, corpus-expansion endpoints, migration 0005, runtime toggles and the
  `--gate`/`--monitor` harness. All are `session_11_live` material and are out of
  scope for this session.
- Multi-index collections, collection routing, query expansion, temporal decay.
- Auth, rate limiting, mutation testing.
- Changing the estimate unit: hours stay hours.
- Choosing an LLM judge for entailment; this spec stops at referential integrity
  plus explicit insufficiency.

## Design

### Schema

`schemas.py` gains `MAX_EVIDENCE_CHARS = 1000`, `SourceReference`, and four new
fields on `EstimatedTask`:

```python
class SourceReference(BaseModel):
    chunk_id: int
    document_id: int
    evidence: str            # 1..MAX_EVIDENCE_CHARS, verbatim from the source

class EstimatedTask(BaseModel):
    name: str
    estimated_hours: int | None = None
    rationale: str | None = None
    grounded: bool = False
    sources: list[SourceReference] = []
```

A `model_validator` enforces three rules, each with its own message:

1. `grounded=True` requires at least one source.
2. `grounded=False` forbids sources.
3. `grounded=False` forbids `estimated_hours`.

`chunk_id` and `document_id` stay `int`: both are database integers
(`chunks.id`, `chunks.document_id`) and the repository has no UUID identifiers.
The brief's `str` typing exists because its reference splits the store into three
tables with overlapping sequences; we have one table.

`EstimatedModule` and `GroundedEstimate` keep their shape; the estimate-level
`citations` list stays (default empty) and the verifier checks both levels.

**Rejected:** renaming `name` → `component` and `estimated_hours` → `hours`. It
churns every fixture, the public response and the Streamlit client for no gain, and
the brief explicitly says to adapt the structure to the current model.

### Context block

`context_assembler._BLOCK_TEMPLATE` becomes:

```text
<source id="{chunk_id}" document_id="{document_id}" budget="{budget_id}" sector="{sector}" year="{year}">
```

Attribute order is fixed so the block shape cannot depend on corpus data. A new
`included_chunks(chunks, *, max_tokens)` returns the chunks whose blocks were
actually emitted, from the same inclusion decision as `assemble` and `sources_of`.
The RAGAS collector (spec 019) and the verifier both need that set; deriving it
once is what keeps `contexts`, the prompt and the allowed ids from disagreeing.

### Prompt

`system.j2` is rewritten to require, per line: `grounded`, `sources` with
`chunk_id`/`document_id`/verbatim `evidence`, no invented hours when ungrounded, and
ids that literally appear in `<sources>`. `user.j2`'s retry block names the
dangling ids and repeats the per-line rule. No prompt text is assembled in Python.

### Verifier

New `validation.py` surface:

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
    dangling_citations: list[int]      # sorted, de-duplicated
    lines: list[LineCitation]
    @property
    def has_dangling(self) -> bool: ...

def verify_citations(estimate: GroundedEstimate, retrieved_chunk_ids: set[int]) -> CitationReport
```

Semantics: a line is `insufficient` when `grounded is False`; `dangling` when a
grounded line cites an id outside the set; `grounded` otherwise. `verified_citations`
counts every citation occurrence that resolved, at line and estimate level.
`dangling_citations` is the sorted, de-duplicated union of both levels, so a
fabricated id cannot hide by moving up a level.

`CitationCheck`, `check_citations` and `strip_unknown` are **deleted**.
`check_citations` had two production callers (the orchestrator's pre- and
post-retry checks) and `strip_unknown` only tests; keeping two verifiers would leave
the retry policy and the report free to disagree.

### Chain

`orchestrator._ground` step 6 becomes: verify → log the `citation_report` event
with `request_id` and the five counts → if `has_dangling`, one corrective retry
naming `dangling_citations` → re-verify → `CitationValidationError` (502) if still
dangling. The response gains `citation_report`.

### Client

`streamlit_rag_tab.py` renders a third tab in `streamlit_app_loader.py`: paste a
transcript, see the module/task table with grounded badges, the per-line sources,
the citation report and the retrieved chunks. It is a pure HTTP client and derives
no status of its own.

## Contract

```text
POST /v1/estimate/from-transcript
{"transcript": "…", "top_k": 5}
→ 200 {
  "estimate": {
    "summary": "…",
    "modules": [{
      "name": "Authentication",
      "estimated_hours": 160,
      "tasks": [{
        "name": "OAuth 2.0 backend",
        "estimated_hours": 120,
        "rationale": "Matches AUTH-001…",
        "grounded": true,
        "sources": [{"chunk_id": 7, "document_id": 1, "evidence": "OAuth 2.0 authentication backend … 120"}]
      }]
    }],
    "total_hours": 160,
    "citations": [],
    "confidence_pct": 78,
    "grounded": true
  },
  "query": { … },
  "chunks": [ … ],
  "retrieved": 5,
  "cached": false,
  "validation_retries": 0,
  "pipeline_ms": 4210,
  "citation_report": {
    "total_lines": 4,
    "grounded_lines": 3,
    "dangling_lines": 0,
    "insufficient_lines": 1,
    "verified_citations": 5,
    "dangling_citations": [],
    "lines": [{"module": "…", "component": "…", "status": "grounded",
               "cited_chunk_ids": [7], "dangling_chunk_ids": []}]
  }
}
```

Status codes are unchanged from spec 017: 422 for a bad body or an assembly
failure, 502 for reformulation/generation/citation-validation failure, 500 generic.

## Verification

Observed on 2026-11-15 (counts below are from the final run, after the
fallback-model and history-order fixes landed; the earlier Session-11 run was
976 passed and is superseded):

- `uv run pytest -q` → **989 passed, 24 skipped** (the skips are the
  `postgres`-marked tests). Baseline before the session was 898 passed, so 91
  tests were added or rewritten by the QA team and all of them pass.
- `TEST_DATABASE_URL=… uv run pytest -q` → **1013 passed, 0 skipped**; the
  `postgres`-marked modules pass against the compose database.
- New/rewritten test files, all green:
  `tests/test_estimate_line_schema.py` (16), `tests/test_rag_citations_v11.py`
  (11), `tests/test_rag_context_assembler.py` (10),
  `tests/test_rag_grounded_prompt.py` (7), plus the updated
  `tests/test_grounded_estimate.py` and `tests/test_estimate_transcript_route.py`.
- `uv run python scripts/demo_verify_citations_s11.py` → `ACCEPTANCE: PASS`,
  exit 0, with `dangling_citations=[999]` on a planted id and one line reported
  `insufficient` with `hours=null`.
- Live run inside the container
  (`docker compose exec api uv run python scripts/demo_verify_citations_s11.py --live`):
  6 lines, 4 grounded, 0 dangling, 2 insufficient, 13 verified citations, 0
  validation retries. The structlog `citation_report` event fires once per run.
- The OpenAPI schema served by the running API lists `citation_report` on
  `EstimateFromTranscriptResponse`.
- Manual UI pass: the third Streamlit tab ("Grounded RAG (line citations)")
  rendered a real estimate with the per-line table, the sources and the citation
  report, and the run history renders newest-first with **Estimate N** keeping
  its chronological number. That pass found and fixed two defects no unit test
  covered: an Arrow type error in the task table
  (`Could not convert '—' with type str`) and the history ordering.

Not verified: nothing in this spec is left unrun. The `postgres`-marked suite was
run separately (1013 passed, 0 skipped) and this spec touches no query whose
behaviour differs per dialect.

## Follow-ups

- The semantic layer (does the number follow from the evidence?) is the
  `session_11_live` hallucination gate; this spec deliberately stops at referential
  integrity plus explicit insufficiency.
- `evidence` is stored but never compared against the source text. A verbatim
  check (does `evidence` occur in `RetrievedChunk.content`?) would close the last
  gap in referential integrity, and it is cheap: the chunks are in hand at verify
  time. It was left out because no acceptance criterion asked for it.
- The idempotency store is still process-local (gotcha 83).
- `rationale` is free text with no client-side rendering contract beyond the
  Streamlit table; a future UI could use it to drive an "assumptions" panel.
