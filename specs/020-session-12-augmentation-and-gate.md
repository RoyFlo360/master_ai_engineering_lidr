# 020 — Context augmentation and the semantic hallucination gate

- **Status:** Implemented
- **Date:** 2026-11-21
- **Scope:** `app/generation/rag/quality/` (new), `app/generation/rag/schemas.py`,
  `app/generation/rag/orchestrator.py`, `app/generation/rag/estimate_router.py`,
  `app/generation/rag/context_assembler.py`,
  `app/generation/rag/retrieval/{schemas,pipeline}.py`
- **Supersedes / Superseded by:** — (complements 018 and 019)

## Problem

Session 11 shipped the **referential** half of grounded generation:
`verify_citations` proves a cited `chunk_id` was actually retrieved (spec 018), and
the RAGAS baseline grades the output (spec 019). Two gaps remain:

1. **Referential integrity is not entailment.** A line can cite a real chunk and
   still carry a number that chunk does not support. Nothing checks that today.
2. **The retrieval contract drops the hours.** `RetrievedChunk` has no
   `estimated_hours`, although the chunker writes the value into the chunk's JSONB
   metadata (`app/embedding_pipeline/chunking/structural.py:74`). Without it, no
   numeric anchor is possible, here or in the Session-12 agent.

Context also arrives in raw retrieval order. Long prompts suffer the
"lost in the middle" effect: the model reads the first and last sources and skims
the middle.

## Goals

- `RetrievedChunk.estimated_hours: float | None`, populated from chunk metadata.
- **Augmentation**: compress every source to its key points and edge-load the order
  before the prompt is assembled, without changing any `chunk_id` or the inclusion
  decision.
- **Semantic gate**: grade every grounded line `grounded / degraded / insufficient`
  with a deterministic numeric anchor plus one batched strict judge call per
  estimate, and downgrade `confidence_pct` when a grounded line is degraded.
- The arithmetic half demonstrable for free (`use_judge=False`) over HTTP.

## Non-goals

- **Contradiction synthesis and `task_hours` — deferred. See Follow-ups.**
- Corpus expansion and runtime toggles — spec 021.
- Migration `0005` / `halfvec`: one table, one matching operator class (gotcha 53).
- Any change to `GroundedEstimate`, `EstimatedTask` or the `from-transcript`
  response shape.

## Design

### `estimated_hours` on the contract (L0)

`RetrievedChunk` gains `estimated_hours: float | None = None`. `_chunk_from_row`
(`pipeline.py:62-87`) reads `metadata.get("estimated_hours")` with the same
defensive posture as `project_year`: a missing key or a non-numeric value becomes
`None`, never an exception. `0` is a value, not an absence.

It is a **public field** on `POST /v1/retrieval/search`, so AGENTS.md and
`docs/data-flows.md` change in the same commit.

### Augmentation (`app/generation/rag/quality/augmentation.py`)

Pure functions, no I/O: `extract_key_points`, `compress_chunk`,
`reorder_edge_loaded`, `augment_chunks(compress=…, reorder=…)`. Compression rewrites
only `content`; `chunk_id`, `document_id`, `distance` and `source` are immutable, so
citations and the returned `chunks[]` stay valid.

It runs after retrieval and **before** `assemble` / `sources_of`, so the single
inclusion decision still governs `assemble`, `sources_of` and `included_chunks`
(gotcha 84).

Rejected: compressing inside `assemble` — it would make the assembler impure and
break the property the tests rely on.

### The gate (`app/generation/rag/quality/hallucination.py`)

1. **Numeric anchor** — the anchor is the **median** of the hours recorded by the
   line's cited chunks (those that have a readable value). A line is `degraded` when
   `abs(line.estimated_hours - anchor) / anchor > tolerance`. No anchor (no cited
   chunk carries hours) means the anchor check passes and the judge decides.
2. **Strict judge** — one `LLMWrapper.complete_structured` call per **estimate**
   (not per line), batched over the grounded lines. It is asked for a
   `JudgeVerdicts` object:

```python
class LineVerdict(BaseModel):
    line_index: int = Field(ge=0)   # 0-based index into the grounded lines passed in
    entailed: bool
    reason: str = ""

class JudgeVerdicts(BaseModel):
    verdicts: list[LineVerdict] = Field(default_factory=list)
```

   The gate maps verdicts back by `line_index`. An unavailable judge (a raised call)
   is treated as "no veto": a broken provider must not turn every estimate degraded.

Final status per line, evaluated in this order:

| Condition | Status |
| --- | --- |
| `grounded` is `False` | `insufficient` |
| anchor exists and the deviation exceeds tolerance | `degraded` |
| the judge returned `entailed=False` for this index | `degraded` |
| otherwise | `grounded` |

A degraded line drops `confidence_pct` to 40 and logs one `hallucination_report`
event keyed by `request_id`.

## Contract

```
POST /v1/estimate/stages/verify
{"estimate": {...}, "kept_chunks": [...], "use_judge": true}
→ 200 HallucinationReport{total_lines, grounded_lines, degraded_lines,
                          insufficient_lines, lines[]}
→ 502 hallucination gate failed
```

`HallucinationReport` invariants: `total_lines == grounded_lines + degraded_lines +
insufficient_lines`; a line is `insufficient` iff `grounded == false`.

`POST /v1/estimate/from-transcript` response shape is unchanged; only
`confidence_pct` may drop.

`POST /v1/retrieval/search` chunk objects gain `estimated_hours`.

## Verification

Evidence recorded 2026-11-21 from `uv run pytest -q` (branch `session-12-2026-09`):

- `tests/test_retrieval_row_mapping.py` — the four `estimated_hours` cases green.
- `tests/test_rag_augmentation.py` (15) — key points, compression preserves ids,
  edge-load order, `sources_of` unchanged.
- `tests/test_rag_hallucination.py` (16) — anchor median, three statuses, one judge
  call per estimate for N in {1,5,20}, counts add up.
- `tests/test_rag_quality_performance.py` (6) — one judge call; linear augmentation.
- `tests/test_rag_quality_security.py` (12) — decision table, planted `999999`
  rejected, control chars, no chunk text in logs.
- `tests/test_rag_quality_wiring.py` (8) — augmentation and the gate are actually
  called by the chain and the assemble route, and the setting changes the context.
- Full suite: **1193 passed, 24 skipped**.

Live (docker compose, 60-chunk corpus): `POST /v1/estimate/stages/verify` with three
lines against a 100 h anchor returned
`{total_lines: 3, grounded: 1, degraded: 1, insufficient: 1}` — the 120 h line
`grounded` (deviation 0.2), the 900 h line `degraded` (8.0), the unsupported line
`insufficient`.

Not verified: the judge's *rejection* path against real corpus output. The live
grounded run returned five `insufficient` lines (the model declined to ground), so
the judge has only been exercised with fakes — the free anchor was verified live.

## Follow-ups

### DEFERRED — contradiction synthesis + `task_hours` (do this FIRST next session)

`quality/synthesis.py` (`HourRange` from the dispersion of neighbour hours) and the
`task_hours` consensus it feeds are **not built**, and neither is the 20k-line
`data/task_corpus.json` (`historical_task` chunks) they search.

Nothing in Session 12 needs them. **The reference's `session_12_live` does** — its
phase-2 `/hours` imports `task_hours.estimate_all`, which imports
`quality.synthesis.synthesize_range`. The next plan must port, in this order:

1. `data/task_corpus.json` + a `historical_task` chunk type + its ingestion path.
2. `task_hours.py` (`compose_task_search_text`, `distance_weighted_consensus`,
   `estimate_one`, `estimate_all`).
3. `quality/synthesis.py` + `HourRange`.
4. Only then the two-phase `/structure` + `/hours` route.

It is the most time-consuming item in that branch and every later phase depends on
its chunk type and corpus. Do not half-port it. Recorded as gotcha 89 in
`AGENTS.md`.

### Other

- The judge is one billed call per estimate. If that proves expensive, cache by the
  cited-id set.
- Compression is the extractive path only: free and deterministic, nothing to
  hallucinate.
