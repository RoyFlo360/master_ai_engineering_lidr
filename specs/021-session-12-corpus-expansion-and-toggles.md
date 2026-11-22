# 021 — Incremental corpus expansion and runtime retrieval toggles

- **Status:** Implemented
- **Date:** 2026-11-21
- **Scope:** `app/generation/rag/index_service.py` (new), `app/routers/corpus_index.py`
  (new), `app/persistence/repositories/jobs.py`, `app/runtime_config.py` (new),
  `app/routers/config.py` (new), `app/config.py`, `app/dependencies.py`, `app/main.py`
- **Supersedes / Superseded by:** —

## Problem

The corpus is fixed at ingest time. `POST /embeddings/ingest` takes one document;
there is no way to add a batch, follow its progress, or see how big the corpus is.
Retrieval quality cannot be improved without a manual script run by hand.

Separately, every quality stage landed in spec 020 is switched by a `Settings`
boolean, which is read at import: changing one means editing `.env` and restarting
the API. That makes "same transcript, gate on versus off" impossible to show in a
single session.

## Goals

- `POST /embeddings/index/runs` (202 + job), `GET /embeddings/index/jobs/{job_id}`,
  `GET /embeddings/index/stats` — on the existing `documents` / `chunks` tables and
  `RagIngestService`.
- Runtime toggles for the three quality stages plus the gate's numeric knob, readable
  and writable over HTTP, with `Settings` as the fallback when Redis is unreachable.
- The Streamlit RAG tab gains a toggle panel, so flipping a stage is one click.

## Non-goals

- **Contradiction synthesis and `task_hours` — deferred. See Follow-ups.**
- Migration `0005`, three chunk tables, a `historical_task` chunk type.
- Re-embedding the corpus or changing the embedding model.
- Auth and rate limiting on these routes (documented posture of this repo).

## Design

### Corpus expansion (`CorpusIndexService`)

Wraps `RagIngestService` one document at a time, so the existing
single-transaction guarantee and the duplicate-`source_path` 409 hold per document
(gotcha 51). The route is a `BackgroundTask` that advances the job row's progress
counter; `GET /stats` reports **one** collection (`budget`) with its chunk count and
whether the HNSW index exists.

Rejected: a batch endpoint that ingests N documents in one transaction — one bad
document would roll back the healthy ones.

`JobsRepository` gains `set_documents_count(job_id, count)` so a running job can
report progress before it completes. Our ingestion job row already carries
`documents_count` (`app/persistence/models.py:64`), so no migration is needed.

### Runtime toggles (`app/runtime_config.py`)

Redis hash `estimator:runtime_config`, `Settings` values as defaults. A read failure
degrades to `Settings` rather than erroring — the same posture as
`EstimationSemanticCache`'s `available = False` (gotcha 11).

Keys exposed: `hallucination_gate_enabled`, `augmentation_enabled`,
`augmentation_compress`, `augmentation_reorder`, `synthesis_enabled` (declared and
inert under spec 020), plus `hallucination_numeric_tolerance`.

Resolution order, and the decision table the tests pin: **Redis value → `Settings`
default → `Settings` default on read failure**.

## Contract

```
POST /embeddings/index/runs
{"documents": [ {...Budget...} ], "document_type": "historical_budget",
 "chunk_type": "budget_component"}
→ 202 {job_id, documents_total, status}

GET /embeddings/index/jobs/{job_id}
→ 200 {job_id, status, documents_processed, error_message, started_at, finished_at}
→ 404 unknown job

GET /embeddings/index/stats
→ 200 {collections: [{collection, documents, chunks, hnsw_indexed}], total_chunks}
→ 500 no OpenAI key or a non-Postgres URL (generic body, no exception text)

POST /embeddings/index/runs with > 200 documents or an unknown field → 422
```

```
GET /api/v1/config/retrieval  → effective values + their defaults
PUT /api/v1/config/retrieval  {"hallucination_gate_enabled": false, ...}
→ 200 effective values
→ 422 unknown key or an out-of-range number
```

## Verification

Evidence recorded 2026-11-21 (`uv run pytest -q`, branch `session-12-2026-09`):

- `tests/test_corpus_index_api.py` (6) - 202 + poll to `completed`, 404 unknown job,
  the 200-document cap, an unknown field, and the no-service 500.
- `tests/test_runtime_config.py` (6) - the resolution table (Redis value / Settings
  default / Redis unreachable), an unknown key, an out-of-range knob.
- `tests/test_runtime_config_wiring.py` (6) - every toggle key has a `Settings`
  field; `synthesis_enabled` is declared and off.
- Live: `GET` -> `PUT` -> `GET` on `/api/v1/config/retrieval` round-trips through
  the Redis hash `estimator:runtime_config`; an unknown key is 422. The Streamlit
  RAG tab renders the panel from the same endpoint.

Not verified: a large corpus-expansion batch (only a small run was exercised live).

## Follow-ups

### DEFERRED — contradiction synthesis + `task_hours` (do this FIRST next session)

`quality/synthesis.py`, the `task_hours` consensus, and the 20k-line
`data/task_corpus.json` whose `historical_task` chunks they search are **not built**.
`synthesis_enabled` is declared here and **inert**. Nothing in Session 12 reads a
range; the reference's `session_12_live` needs all three, and its phase-2 `/hours`
imports `task_hours.estimate_all`, which imports `quality.synthesis.synthesize_range`.

Port order for the next plan: `task_corpus` + chunk type → `task_hours` → synthesis →
the two-phase route. It is the most time-consuming item in that branch. Recorded as
gotcha 89 in `AGENTS.md`.

### Other

- `GET /stats` reports one collection. A multi-index corpus is a later session.
- Progress is coarse (documents processed); per-document progress would need a job
  event table.
