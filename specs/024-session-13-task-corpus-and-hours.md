# 024 — Task-level corpus, `task_hours` and contradiction synthesis

- **Status:** Implemented
- **Date:** 2026-11-29
- **Scope:** `scripts/build_task_corpus.py` (new), `data/task_corpus.json` (new,
  generated), `app/embedding_pipeline/chunking/structural.py`,
  `app/embedding_pipeline/ingest_service.py`,
  `app/embedding_pipeline/store/repository.py` (the `chunk_type` parameter and the
  `search` predicate), `app/generation/rag/task_hours.py` (new),
  `app/generation/rag/quality/synthesis.py` (new), `app/config.py`
  (`SYNTHESIS_ENABLED` gains its consumer)
- **Supersedes / Superseded by:** fulfils the deferred item recorded in spec 020's
  Follow-ups and `AGENTS.md` gotcha 89

## Problem

Session 10's estimate is a module → task breakdown, but the only corpus we have
is **budget-component** granularity: 17 budgets → 60 chunks, one chunk per
component (`app/embedding_pipeline/chunking/structural.py:71`). `task_hours`
— the per-task neighbour consensus the reference's `session_12_live` builds on —
does not exist: no `app/generation/rag/task_hours.py`, no
`data/task_corpus.json`, no `historical_task` chunk type
(`BUDGET_COMPONENT = "budget_component"` is the only one,
`app/embedding_pipeline/store/repository.py:29`). Contradiction synthesis
(`quality/synthesis.py`, `HourRange`) is absent and `SYNTHESIS_ENABLED` is
declared and inert (`app/config.py:149`; gotcha 89).

Without this, the LangGraph graph (spec 026) and the live two-phase agent (spec
025) search project components, not task-level historical hours, and
`derive_task_hours` has no analogues to weight.

## Goals

- A deterministic, seeded task corpus: modules → tasks with recorded hours,
  emitted as our existing `BudgetComponent` shape so the frozen structural
  chunker (`structural.py:22` "Output is frozen") consumes it unchanged.
- A `historical_task` chunk type, written by the ingest path and filterable from
  the store, in the **same** `chunks` table (no new table, no new index).
- `app/generation/rag/task_hours.py`: `compose_task_search_text`,
  `distance_weighted_consensus`, `estimate_one`, `estimate_all`. A task with no
  neighbour under the distance threshold returns `has_match=False`, never `0`.
- `app/generation/rag/quality/synthesis.py`: `HourRange` and `synthesize_range`
  on the coefficient of variation, consumed by `task_hours` only when
  `SYNTHESIS_ENABLED` resolves true.

## Non-goals

- A second classification vocabulary or a second `chunks` table. One table, one
  HNSW index, `vector_cosine_ops` (spec 015, gotcha 53).
- Copying the reference's 20,095-line `data/task_corpus.json`. Ours is generated
  from our own seed and pinned by a test.
- Changing `BUDGET_COMPONENT`'s behaviour: `chunk_types=None` keeps today's
  search exactly.
- Any endpoint. The routes that consume these functions are spec 025.

## Design

**Corpus.** `scripts/build_task_corpus.py` generates modules → tasks with hours
from a fixed seed (`random.Random(<seed>)`), each task a `BudgetComponent` with
`component_id` `"<module-slug>::<task-slug>"`, a description that names the
module, and `tech_stack` from a curated list. `--generate-only` writes
`data/task_corpus.json`; `--ingest` posts each budget through the real
`/embeddings/ingest` path with `document_type="historical_task_breakdown"`. The
generator is deterministic: the same seed produces byte-identical JSON, so a
re-run is idempotent against the unique `source_path`.

**Chunk type.** A `HISTORICAL_TASK = "historical_task"` constant beside
`BUDGET_COMPONENT`. `persist_document_with_chunks` gains a `chunk_type`
parameter defaulting to `BUDGET_COMPONENT`; `RagIngestService.ingest` passes it
(derived from `document_type`). `ChunkStore.search(chunk_types=...)` adds an
optional `ChunkRow.chunk_type.in_(...)` predicate; `None` is the pre-change
query. This is the smallest change that makes "search only task chunks"
expressible without a second index.

**Consensus.** `distance_weighted_consensus(neighbors: list[tuple[int, float]])`
mirrors the reference's math: inverse-distance weighted mean for hours, a
reliability blending similarity with agreement, and a dispersion (coefficient of
variation). The weight floor `_WEIGHT_EPS` stops a near-exact match from silencing
its neighbours. `estimate_one` composes the search text, embeds it through the
existing retriever, filters to `historical_task`, and calls the consensus;
`estimate_all` runs it per task. `synthesize_range` returns an `HourRange` only
when the dispersion exceeds the contradiction threshold; otherwise a point.

## Contract

```python
# task_hours.py
def compose_task_search_text(module: str, name: str, description: str | None) -> str
def distance_weighted_consensus(neighbors: list[tuple[int, float]]) -> tuple[int, float, float]
async def estimate_one(module, name, description, *, top_k, distance_threshold,
                        synthesis: bool = False, contradiction_threshold: float = 0.35) -> TaskHoursEstimate
async def estimate_all(modules, *, top_k=None, distance_threshold=None) -> TaskHoursResult

# synthesis.py
class HourRange(BaseModel): low: int; high: int; point: int | None; reason: str
def synthesize_range(hours: list[int], *, contradiction_threshold: float = 0.35) -> HourRange | None

# repository.py
async def search(self, session, *, query_vector, k, distance_threshold=None,
                 chunk_types: list[str] | None = None) -> list[Row]
```

`TaskHoursEstimate` and `TaskHoursResult` land in spec 025's contract block; the
`has_match=False` row carries `estimated_hours=None`, `reliability=None`.

## Verification

Evidence recorded 2026-11-29:

- `uv run pytest -q tests/test_task_corpus.py tests/test_retrieval_chunk_type.py tests/test_task_hours.py tests/test_synthesis.py` → **28 passed**.
- `uv run python scripts/build_task_corpus.py --generate-only` → `wrote 14 budgets / 155 tasks to data/task_corpus.json (seed 1300)`.
- `uv run pytest -q` → **1238 passed, 24 skipped, 3 warnings in 41.92s** (the four ingest-service fakes were extended for the new `chunk_type` argument).

Not verified: the real ingest into Postgres (embeddings are billed; see the plan's two authorized operations) and retrieval quality on the generated corpus at scale.

## Follow-ups

- `SYNTHESIS_ENABLED` stops being inert here; gotcha 89 is rewritten from "not
  built" to "built, here".
- The two-phase routes that consume `estimate_all` are spec 025.
