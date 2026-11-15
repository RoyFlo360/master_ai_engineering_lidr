# 019 — Session 11: RAGAS generation-quality baseline

- **Status:** Implemented
- **Date:** 2026-11-15
- **Scope:** `evals/golden_generation_s11.json`, `scripts/eval_generation_s11.py`,
  `scripts/score_ragas_s11.py`, `pyproject.toml` (dev group), `tests/**`,
  `session11_report.md`
- **Supersedes / Superseded by:** — (extends
  [016](016-session-10-hybrid-and-rerank.md)'s retrieval golden set; does not
  supersede it)

## Problem

The repository measures retrieval — precision@k over `evals/golden_retrieval.json`
— and never measures the **generated estimate**. Session 10's report says why that
matters: hybrid search and reranking showed no precision gain on a 60-chunk corpus,
so the remaining quality question is no longer "are the right chunks retrieved" but
"does the answer follow from them". Nothing in the suite answers the second
question, and a prompt change is currently unmeasurable.

## Goals

- One golden **generation** set: the five Session-10 queries, each with a transcript
  and an expert `ground_truth` whose ids and hour figures exist in the corpus.
- A collector that runs the real chain and records the four RAGAS inputs.
- A scorer that computes `faithfulness`, `answer_relevancy`, `context_precision` and
  `context_recall` and prints one row per query plus an average.
- A reproducible baseline table written into `session11_report.md`, produced by a
  real run and never hand-adjusted.
- The pytest suite stays hermetic: no test imports ragas, no test reaches a provider.

## Non-goals

- The `--gate` / `--monitor` / `--compare` harness, thresholds and CI gating. That
  is `session_11_live` material.
- Judged relevance or NDCG for retrieval (the Session-10 follow-up).
- Re-tuning retrieval, the reranker or the prompt to improve a metric.
- A second corpus or a second embedding model.
- Any UI for the metrics.

## Design

### The golden set

`evals/golden_generation_s11.json` extends `evals/golden_retrieval.json`:

```json
{
  "description": "…",
  "source": "evals/golden_retrieval.json (Q1-Q5)",
  "corpus": "data/budgets_sample.json",
  "judge_model": "…",
  "embedding_model": "text-embedding-3-small",
  "queries": [
    {"id": "Q1", "query": "…", "transcript": "…",
     "relevant_budget_ids": ["BUD-2024-001", "BUD-2024-003"],
     "ground_truth": "…", "note": "…"}
  ]
}
```

Rules the set must satisfy, enforced by `tests/test_golden_generation_set.py`:

- `query` and `relevant_budget_ids` are copied verbatim from the retrieval set.
- Every quoted `[A-Z]+-\d{3}` component id exists in one of the item's budgets.
- Every transcript is at least 100 characters (the route's minimum).
- Five items. No copied numbers: the reference's own baseline is not an input.

`ground_truth` is **corpus-derived prose**: it names the modules, the historical
component ids and their hours, exactly as an expert reading those budgets would.

### Collector

`scripts/eval_generation_s11.py` runs the real chain per item: reformulate →
retrieve (permissive distance threshold, so RAGAS grades generation rather than the
soft-fail gate) → `included_chunks` → `generate_estimate` → `verify_citations`. It
records:

- `question` — the golden `query`
- `answer` — `render_estimate_text(estimate)`, a deterministic plain-text rendering
- `contexts` — the **included** chunks' contents, i.e. what the generator saw
- `ground_truth` — the golden reference
- `citation_report` — as a plain dict, so the run is auditable

Two modes: `--collect-only PATH` (no scoring) and `--limit N`. The module imports
no scoring library.

### Scorer

`scripts/score_ragas_s11.py` imports **only** the scoring stack, with a stub for
`langchain_community.chat_models.vertexai`: ragas 0.4.x imports it at module load and
our `langchain-community 0.4.2` no longer ships it (verified
`ModuleNotFoundError`, 2026-11-15). The shim is installed before the ragas import
and is idempotent. `ragas` is imported lazily inside the scoring function so
importing the module stays free.

ragas and datasets live in the project's `dev` dependency group. The bump of
`langchain-core` 1.7.0 → 1.8.0 that comes with them is accepted in Phase 0, gated
by the full suite before any Session-11 code exists. (An isolated venv was
considered and rejected: the vertexai shim is required either way, so the venv
bought separation without removing the workaround.)

### Isolation

The collector must not import ragas and a test must assert that; the scorer must not
import the app. This is the same split the reference uses, and it is why the two
CLIs exist instead of one.

## Contract

```text
uv run python scripts/eval_generation_s11.py --collect-only var/s11_samples.json [--limit 5]
  → writes a JSON list of {id, question, answer, contexts[], ground_truth,
                           citation_report, latency_ms}

uv run python scripts/score_ragas_s11.py var/s11_samples.json --out var/s11_ragas.json
  → prints:
    | query | faithfulness | answer_relevancy | context_precision | context_recall |
    | Q1    | 0.000        | 0.000            | 0.000             | 0.000            |
    …
    | **average** | … |
  → writes the JSON scores and a markdown snippet
```

Prerequisites: a live API or in-process stack with `data/budgets_sample.json`
ingested, `OPENAI_API_KEY` for embeddings and the judge, and a chat key for the
generator. Without them the collector fails loudly; no table is fabricated.

## Verification

Observed on 2026-11-15, one run, nothing hand-adjusted:

- `uv run pytest -q` → **989 passed, 24 skipped** (976 at the time the RAGAS table
  was produced; the later count includes the fallback-model and history-order
  fixes). The new eval tests are
  `tests/test_golden_generation_set.py` (6), `tests/test_ragas_scripts.py` (11) and
  `tests/test_streamlit_rag_tab.py` (15).
- Golden set audit (independent of the test): 33 distinct quoted component ids,
  **0 missing from `data/budgets_sample.json`**, **0 hour mismatches** across every
  `ID, NNN h` pair in every `ground_truth`, minimum transcript length 1,191 chars.
- Collector, inside the container against the live corpus:
  `docker compose exec api uv run python scripts/eval_generation_s11.py --collect-only var/s11_samples.json`
  → `Collected 5 sample(s)`, each with `contexts=5` and
  `dangling_lines=0` (Q1 4 grounded lines, Q2 4, Q3 4, Q4 3, Q5 4).
- Scorer, on the host:
  `uv run --env-file .env --extra ragas python scripts/score_ragas_s11.py var/s11_samples.json --out var/s11_ragas.json`
  → the table reproduced in `session11_report.md` §1 (average: faithfulness
  0.811, answer_relevancy 0.359, context_precision 1.000, context_recall 0.519).
- `ragas` 0.4.4 + `datasets` 5.2.0 installed from the extra; `langchain-core`
  stayed at **1.7.0** — the feared bump did not materialise.
- The vertexai stub was exercised: `import scripts.score_ragas_s11` then
  `_install_vertex_shim()` then `import ragas` + all four metrics succeeds;
  importing the scorer alone leaves `ragas` out of `sys.modules`.

Not verified: a second scoring run (so the judge's variance is unmeasured), and
any correlation between these metrics and an expert's judgement beyond the five
reference answers.

## Follow-ups

- Turn the one-off baseline into the `--gate` / `--monitor` harness (live session).
- **`context_precision` = 1.000 on all five queries is not a result.** With `k=5`
  over a 60-chunk corpus restricted to budget components and a 0.65 distance floor,
  the metric has no room to fail. Growing the corpus past 60 chunks — and adding
  queries whose relevant budgets are genuinely hard to find — is the prerequisite
  for the metric to mean anything.
- `answer_relevancy` at 0.062 on Q2 deserves a look before the RAGAS table is used
  as a regression baseline: it may be a phrasing artefact of rendering an estimate
  as a flat component list rather than an answer.
- Judge variance: one run, one judge model. A second run would bound it.
- `ragas` is an optional extra (`uv run --extra ragas …`), not a dev dependency:
  `scikit-network` has no linux/py3.14 wheel and the slim image has no `g++`.
- The scorer uses `ragas.metrics.<name>`, which emits a deprecation warning in
  0.4.4 pointing at `ragas.metrics.collections`. Port before ragas 1.0.
