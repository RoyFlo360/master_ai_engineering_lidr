# Session 11 report — verifiable line-level citations and the RAGAS baseline

- **Run date:** 2026-11-15 (local).
- **Machine:** Windows host, Docker Desktop; the API, Postgres and Streamlit ran in
  containers, the collector ran inside the `api` container, the scorer on the host
  in the project venv with the `ragas` extra.
- **Corpus state:** `data/budgets_sample.json`, 17 budgets / 60 `budget_component`
  chunks, ingested on 2026-11-15 with `scripts/query_examples.py`. No other corpus
  was present.
- **Models:** generator `deepseek/deepseek-flash`; reformulator `gpt-4o-mini`;
  RAGAS judge `gpt-4o-mini`; embeddings `text-embedding-3-small`.
- **Implementation:** specs [018](../specs/018-session-11-verifiable-citations.md)
  and [019](../specs/019-session-11-ragas-baseline.md).

Every number below is copied from one recorded run. Nothing was hand-adjusted, and
no prompt or threshold was re-tuned after measuring.

---

## 1. The RAGAS baseline

Produced by `scripts/eval_generation_s11.py --collect-only var/s11_samples.json`
then `uv run --extra ragas python scripts/score_ragas_s11.py var/s11_samples.json`.
Five queries, one run each, reference answers from
`evals/golden_generation_s11.json`.

| query | faithfulness | answer_relevancy | context_precision | context_recall |
| --- | --- | --- | --- | --- |
| Q1 | 0.976 | 0.463 | 1.000 | 0.556 |
| Q2 | 0.955 | 0.062 | 1.000 | 0.667 |
| Q3 | 0.549 | 0.397 | 1.000 | 0.500 |
| Q4 | 1.000 | 0.695 | 1.000 | 0.429 |
| Q5 | 0.577 | 0.178 | 1.000 | 0.444 |
| **average** | **0.811** | **0.359** | **1.000** | **0.519** |

Artefacts: `var/s11_samples.json` (61 KB, the four RAGAS inputs plus each run's
citation report), `var/s11_ragas.json`, `var/s11_ragas.md`. All under `var/`,
which is gitignored — the table above is the durable record.

### The three most notable results

**`context_precision` is a perfect 1.000 on all five queries and means almost
nothing.** Every retrieved chunk came from a labelled relevant budget, but with
`k=5` over a 60-chunk corpus restricted to budget components, precision is nearly
guaranteed: the retrieval floor already excludes unrelated topics (calibrated
0.43–0.60 for relevant queries vs 0.71–0.72 for an unrelated one). A metric that
cannot fail is not a measurement; the honest reading is that this corpus is too
small to stress `context_precision` at all.

**`answer_relevancy` averages 0.359, and Q2 scores 0.062.** Faithfulness at 0.955
alongside relevancy at 0.062 on the same query is the signature of the classic
RAG failure: the answer is built faithfully from the retrieved chunks but does not
read like an answer to the question asked. Q2 («headless e-commerce storefront»)
retrieved a storefront budget and produced a component-by-component decomposition
whose phrasing barely overlaps the question. Faithfulness rewards copying, and
relevancy punishes not answering — which is exactly why the two must be read
together (Goodhart's law, from the plan).

**`context_recall` at 0.519 with `faithfulness` at 0.811 is the real gap.** The
generator is largely faithful to what it was shown, but roughly half the reference
answer's content was never retrieved. On this corpus that is a labelling artefact
as much as a retrieval one: Q1 and Q5 share the same label set
(`BUD-2024-001`, `BUD-2024-003`), so four of the five queries carry a "borderline"
second budget, and a `ground_truth` that names components from both cannot be
recalled by a `k=5` context that fits only one budget's components.

---

## 2. Citation verification

### 2.1 The offline acceptance demo (reproducible)

`uv run python scripts/demo_verify_citations_s11.py` — a fixture carrying one
planted dangling id (`999`, never retrieved) and one line with no evidence, run
through the production `verify_citations`. Exit code 0.

```
=== Citation verification report ===
lines: 4  grounded: 2  dangling: 1  insufficient: 1
verified citations: 2
dangling citations: [999]

module                     line                            status        cited -> dangling
------------------------------------------------------------------------------------------------
Authentication & SCA       OAuth 2.0 backend               grounded      [101] -> -    hours=120
Authentication & SCA       Strong customer authentication  grounded      [102] -> -    hours=120
Transaction ledger         Transaction ledger service      dangling      [999] -> [999]    hours=140
Regulatory reporting       BaFin reporting export          insufficient  [] -> -    hours=null

[PASS] grounded lines cite a real retrieved source — 2 grounded line(s), none dangling
[PASS] a planted dangling citation is detected — dangling_citations=[999]
[PASS] a line without evidence is flagged insufficient, with no hours — insufficient=1, ungrounded-with-hours=[]

ACCEPTANCE: PASS
```

### 2.2 A real run

`docker compose exec api uv run python scripts/demo_verify_citations_s11.py --live`
— the built-in neobank brief through the real chain (5 chunks retrieved, 0
validation retries).

```
lines: 6  grounded: 4  dangling: 0  insufficient: 2
verified citations: 13
dangling citations: []

OAuth 2.0 authentication b  OAuth 2.0 authorization code a  grounded      [10684, 10684] -> -  hours=120
PSD2 open banking connecto  PSD2/Berlin Group account info  grounded      [10685, 10685] -> -  hours=160
Transaction ledger service  Double-entry ledger with idemp  grounded      [10686, 10686] -> -  hours=140
Push and email notificatio  Event-driven transaction and s  grounded      [10687, 10687] -> -  hours=60
Python backend delivery (t  Port of the Ruby on Rails comp  insufficient  [] -> -               hours=null
React Native mobile app     React Native client applicatio  insufficient  [] -> -               hours=null
```

The two insufficient lines are the point of the whole change. The brief asks for a
Python backend and a React Native app; every retrieved chunk is a Ruby on Rails
backend. The model reported both as unsupported, with no hours, instead of
inventing a figure. Before this session an estimate would have carried a number
there and a citation to a budget that does not cover it.

The `citation_report` structlog event fires once per chain run:

```
citation_report  dangling_citations=[] dangling_lines=0 grounded_lines=4
                 insufficient_lines=2 request_id=None total_lines=6 verified_citations=13
```

### 2.3 The Streamlit surface

`streamlit_app_loader.py` now has a third tab, **Grounded RAG (line citations)**
(`streamlit_rag_tab.py`). The same transcript submitted through the UI rendered:

- total hours **480**, confidence **38%**, evidence **grounded**, plus the search
  string the reformulator produced;
- **Modules and tasks** — the per-line table with the evidence badge per line;
- **Sources per line** — `chunk_id`, `document_id` and the verbatim `evidence` span;
- **Citation report** — Lines 6, Grounded 4, Dangling 0, Insufficient 2, with
  "All citations are traceable to retrieved chunks." and
  "9 verified citation occurrence(s); 2 line(s) admitted to having no evidence.";
- **Retrieved chunks (5)** and **Run details** expanders.

That manual pass is what found the one UI defect of the session — see §4.

---

## 3. What the acceptance criteria now have as evidence

| Brief criterion | Evidence |
| --- | --- |
| every `grounded=True` line cites at least one real retrieved source | schema validator (`test_grounded_without_sources_is_rejected`), plus 4 grounded lines / 13 verified citations on a live run |
| the verifier detects a planted dangling citation | `demo_verify_citations_s11.py` prints `dangling_citations=[999]`, `ACCEPTANCE: PASS`; 11 unit tests |
| lines without evidence are flagged and carry no invented hours | validator rejects ungrounded-with-hours; live run shows 2 `insufficient` lines with `hours=null` |
| RAGAS returns the four metrics for five queries plus an average | the table in §1, from one recorded run |

---

## 4. Defects found while verifying (and fixed)

- **The tasks table crashed the UI.** `module_rows` put `"—"` for an ungrounded
  line's hours into the same column as integers, and pyarrow refused the column:
  `ArrowInvalid: Could not convert '—' with type str: tried to convert to int64`.
  Only manual testing found it — the unit tests exercise the row builders, not the
  Arrow conversion. Fixed by rendering every sparse cell as a string in
  `module_rows`, `source_rows` and `chunk_rows`.
- **`ragas` in the `dev` group broke the container.** `ragas` pulls
  `scikit-network`, which has no linux/py3.14 wheel and needs `g++`; the slim image
  has none, so `uv sync` inside the `api` container failed and with it
  `docker compose exec api pytest -q`. Moved to an optional extra
  (`uv run --extra ragas …`), which is honest: scoring needs an OpenAI key and a
  live corpus and never happens inside the image.
- **`context_precision` = 1.000 is a measurement artefact, not a result** (§1).
- **The fallback deployment was configured and unusable.** Reported from the UI,
  which is the point of having one. Two bugs behind it: the Router received the
  DeepSeek-only `extra_body={"thinking": {"type": "disabled"}}` on the *call*, so
  the OpenAI fallback answered `BadRequestError: Unrecognized request argument
  supplied: thinking`; and the fallback deployment carried the **Anthropic** key
  while its model is an OpenAI one. Provider kwargs and the key now live on each
  deployment (`LLMWrapper._deployment_params`). Fixed by forcing a primary failure:
  `provider=openai model=gpt-4o-mini-2024-07-18` now serves, and the dated id is
  priced instead of reported as `$0.00`. The default fallback is `gpt-4o-mini`
  (`DEFAULT_FALLBACK_MODEL`), which the Streamlit sidebars import rather than
  repeat as a literal — the literal is how the UI advertised a model the API was
  not using.

---

## 5. Reproduction

```powershell
docker compose up -d
docker compose exec -T api sh -c "cd /srv/app && uv run python scripts/query_examples.py"
docker compose exec -T api sh -c "cd /srv/app && uv run python scripts/eval_generation_s11.py --collect-only var/s11_samples.json"
uv run --env-file .env --extra ragas python scripts/score_ragas_s11.py var/s11_samples.json --out var/s11_ragas.json
uv run python scripts/demo_verify_citations_s11.py --offline
docker compose exec -T api sh -c "cd /srv/app && uv run python scripts/demo_verify_citations_s11.py --live"
uv run streamlit run streamlit_app_loader.py   # third tab
```

Cost of the recorded runs: five collector runs ≈ $0.012 in generation and
reformulation, plus the RAGAS judge calls. The RAGAS table is one sample per
query; a second run would bound the judge's variance, which this report does not
claim to know.
