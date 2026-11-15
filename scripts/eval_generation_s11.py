#!/usr/bin/env python3
"""Collect the four RAGAS inputs for the Session-11 golden *generation* set.

This script only **collects**; it never scores. One run per golden query goes
through the real grounded-estimation chain:

    transcript ─► reformulate ─► retrieve ─► included chunks
               ─► generate_estimate ─► verify_citations

and records what RAGAS needs: ``question``, ``answer``, ``contexts``,
``ground_truth`` — plus the ``citation_report``, so a reader can audit the run
without re-running it.

Why the functions are reused rather than re-implemented: the point of a baseline
is to measure the chain a client actually gets. Duplicating retrieval or
generation here would let the score describe code nobody runs. Every step below
is the same function ``app/generation/rag/orchestrator.py`` calls.

Usage::

    uv run python scripts/eval_generation_s11.py --collect-only var/s11_samples.json
    uv run python scripts/eval_generation_s11.py --collect-only var/s11_samples.json --limit 2

Then score them::

    uv run python scripts/score_ragas_s11.py var/s11_samples.json --out var/s11_ragas.json

Prerequisites, all of them real:

* a live in-process stack — Postgres reachable through ``DATABASE_URL`` with the
  corpus already ingested (``data/budgets_sample.json``, 60 chunks);
* ``OPENAI_API_KEY`` for the query embedding (``EMBEDDING_MODEL``, default
  ``text-embedding-3-small``);
* a chat provider key for the generator and the reformulator
  (``PRIMARY_MODEL`` / ``DEEPSEEK_API_KEY`` unless the deployment overrides it).

Without them the run fails loudly. **No number in the output may be hand-adjusted
or back-filled**: a baseline that was edited by hand is worse than no baseline,
because it hides exactly the regression it was built to catch. If a run fails,
fix the stack and run it again.

Two deliberate choices:

* **Permissive distance threshold.** The chain's own gate drops chunks beyond
  ``RETRIEVAL_DISTANCE_THRESHOLD`` so it can answer "no analogue in the corpus".
  For the generation baseline the gate would grade retrieval, not generation, so
  it is widened to :data:`PERMISSIVE_DISTANCE_THRESHOLD` — contexts are then what
  the generator saw, and ``context_precision`` can say something about relevance.
* **No scoring imports.** This module imports the app lazily and never imports
  ``ragas``, so it runs in the project venv without the scoring extras.

Nothing here touches the network at import time and no provider is constructed at
import time: both happen inside :func:`collect_all`, one per run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # runnable as a file as well as a module.
    sys.path.insert(0, str(ROOT))

#: The golden generation set this collector reads.
GOLDEN_PATH = ROOT / "evals" / "golden_generation_s11.json"

#: Cosine-distance floor used while collecting. ``Settings.RETRIEVAL_DISTANCE_THRESHOLD``
#: (0.65) is the *chain's* gate: it exists so an unrelated brief can be reported as
#: "no analogue". A generation baseline must not inherit that gate, or a low
#: ``context_precision`` would describe the gate rather than the generator. The
#: pgvector cosine distance is bounded by 2.0, so 1.5 admits almost everything the
#: vector branch returns while still dropping pure noise.
PERMISSIVE_DISTANCE_THRESHOLD = 1.5

#: Chunks requested per query. Matches the retrieval golden set's ``k``.
DEFAULT_TOP_K = 5

#: Markers used in the rendered answer. ``grounded`` and ``insufficient`` are the
#: same two words the citation report uses, so a reader of the sample can cross a
#: task line against its report line without translating vocabulary.
MARKER_GROUNDED = "grounded"
MARKER_INSUFFICIENT = "insufficient"


# --- pure renderers ---------------------------------------------------------


def _hours_text(hours: int | None) -> str:
    """One hour figure, or an explicit "not stated" — never a silent zero."""
    return "hours not stated" if hours is None else f"{hours} h"


def render_estimate_text(estimate: Any) -> str:
    """Render a ``GroundedEstimate`` as deterministic plain text.

    Deterministic matters: the answer string is what the judge scores, and two
    runs over the same estimate must produce byte-identical text, otherwise a
    metric delta could come from the renderer. So the walk is strictly
    module-then-task order, no sets, no sorted-by-anything-else, no timestamps.

    Everything RAGAS needs to see is present: the total hours, the confidence, the
    modules, the tasks with their hours, a per-task evidence marker, and each
    task's ``rationale`` verbatim (it is the only free-text justification the
    schema carries, so paraphrasing it would change what is being graded).

    Args:
        estimate: A ``GroundedEstimate``-shaped object. Attribute access is
            tolerant (``getattr`` with defaults) because this renderer is also used
            by tests with duck-typed stand-ins.

    Returns:
        Plain text, newline separated, no trailing whitespace.
    """
    lines: list[str] = []

    grounded = bool(getattr(estimate, "grounded", False))
    lines.append(f"Summary: {getattr(estimate, 'summary', '')}")
    lines.append(f"Total hours: {getattr(estimate, 'total_hours', 0)}")
    lines.append(f"Confidence: {getattr(estimate, 'confidence_pct', 0)}%")
    lines.append(
        "Evidence status: "
        + (MARKER_GROUNDED if grounded else f"{MARKER_INSUFFICIENT} (no evidence retrieved)")
    )
    lines.append("")

    modules = list(getattr(estimate, "modules", None) or [])
    if not modules:
        lines.append(
            "Modules: none — the retrieved context did not support a module breakdown."
        )

    for module in modules:
        module_hours = getattr(module, "estimated_hours", None)
        lines.append(f"Module: {getattr(module, 'name', '')} — {_hours_text(module_hours)}")
        for task in list(getattr(module, "tasks", None) or []):
            task_grounded = bool(getattr(task, "grounded", False))
            marker = MARKER_GROUNDED if task_grounded else MARKER_INSUFFICIENT
            hours = getattr(task, "estimated_hours", None)
            lines.append(
                f"  Task: {getattr(task, 'name', '')} — {_hours_text(hours)} [{marker}]"
            )

            rationale = getattr(task, "rationale", None)
            if rationale:
                lines.append(f"    Rationale: {rationale}")

            sources = list(getattr(task, "sources", None) or [])
            if not sources:
                lines.append(
                    "    Sources: none — no evidence supports this line as written."
                )
            for source in sources:
                lines.append(
                    "    Source: chunk "
                    f"{getattr(source, 'chunk_id', '?')} (document "
                    f"{getattr(source, 'document_id', '?')}) — "
                    f"{getattr(source, 'evidence', '')}"
                )

    citations = list(getattr(estimate, "citations", None) or [])
    if citations:
        lines.append("")
        lines.append("Citations:")
        for citation in citations:
            lines.append(
                f"  - chunk {getattr(citation, 'chunk_id', '?')}: "
                f"{getattr(citation, 'claim', '')}".rstrip()
            )

    return "\n".join(line.rstrip() for line in lines)


def _report_to_dict(citation_report: Any) -> dict:
    """Serialise a citation report, whatever flavour of pydantic it is.

    ``mode="json"`` is preferred so a report containing a ``Path`` or a ``datetime``
    still lands in the sample as JSON-safe data. A duck-typed fake that only
    accepts ``**kwargs`` is handled by the ``TypeError`` fallback.
    """
    try:
        return citation_report.model_dump(mode="json")
    except TypeError:
        return citation_report.model_dump()


def build_sample(
    item: dict,
    *,
    estimate: Any,
    chunks: list[Any],
    citation_report: Any,
) -> dict:
    """Build exactly one RAGAS sample for one golden item.

    The six keys are fixed by the scoring contract (``ragas`` reads ``question``,
    ``answer``, ``contexts`` and ``ground_truth``; the other two are our audit
    trail). ``contexts`` is the *included* chunks — what the generator actually
    saw, not everything retrieval returned — because a chunk that was truncated
    out of the prompt cannot have grounded the answer.

    Args:
        item: One golden item; ``query``, ``ground_truth`` and ``id`` are read.
        estimate: The estimate produced from ``chunks``.
        chunks: The included ``RetrievedChunk`` objects, in rank order.
        citation_report: The ``CitationReport`` from ``verify_citations``.

    Returns:
        ``{"question", "answer", "contexts", "ground_truth", "citation_report", "id"}``.
    """
    return {
        "question": item["query"],
        "answer": render_estimate_text(estimate),
        "contexts": [chunk.content for chunk in chunks],
        "ground_truth": item["ground_truth"],
        "citation_report": _report_to_dict(citation_report),
        "id": item["id"],
    }


# --- golden set -------------------------------------------------------------


def load_golden(path: Path = GOLDEN_PATH) -> dict:
    """Read the golden generation set and fail loudly on a malformed one."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    queries = payload.get("queries") or []
    if not queries:
        raise SystemExit(f"{path} has no queries")
    for item in queries:
        for field in ("id", "query", "transcript", "ground_truth"):
            if not item.get(field):
                raise SystemExit(f"{path}: {item.get('id', '?')} is missing '{field}'")
    return payload


def _budget_included_chunks(chunks: list[Any], allowed_ids: set[int]) -> list[Any]:
    """The chunks the context assembler actually put in the prompt.

    Prefers the chain's own ``included_chunks`` helper when it exists, so this
    script cannot drift from the assembler's truncation rule; otherwise it derives
    the same list from ``sources_of``/``assemble_with_sources`` ids, which is the
    set the generator was shown and the citation check uses.
    """
    from app.generation.rag import context_assembler

    helper = getattr(context_assembler, "included_chunks", None)
    if helper is not None:
        try:
            included = list(helper(chunks))
        except TypeError:
            # The helper's signature is the peer's contract, not ours: a required
            # argument we do not know about must not break the collector.
            included = []
        # Defensive: if the helper ever disagrees with the id set the context was
        # built from, the id set wins — it is what the citation check grades.
        if included and {chunk.chunk_id for chunk in included} == allowed_ids:
            return included

    return [chunk for chunk in chunks if chunk.chunk_id in allowed_ids]


# --- the real chain (one query per call) ------------------------------------


async def collect_one(item: dict, *, top_k: int = DEFAULT_TOP_K) -> dict:
    """Run the chain once for one golden item and return its RAGAS sample.

    The sequence mirrors ``app/generation/rag/orchestrator.py`` step for step.
    Each import is lazy so importing this module stays free of providers, the
    database and the network.
    """
    from app.config import get_settings
    from app.generation.rag.context_assembler import assemble_with_sources
    from app.generation.rag.estimator import generate_estimate
    from app.generation.rag.query_reformulator import reformulate
    from app.generation.rag.retrieval.pipeline import retrieve
    from app.generation.rag.validation import verify_citations

    settings = get_settings()
    started = time.perf_counter()

    # 1. transcript -> structured query
    query = await reformulate(item["transcript"])

    # 2. retrieve, with the permissive floor described in the module docstring.
    result = await retrieve(
        query=query.search_query,
        top_k=top_k,
        recall_k=settings.RETRIEVAL_RECALL_TOP_K,
        search_mode=settings.RETRIEVAL_SEARCH_MODE,
        rerank=settings.RERANKER_ENABLED,
        rrf_k=settings.RRF_K,
        rerank_top_n=settings.RERANK_TOP_N,
        distance_threshold=PERMISSIVE_DISTANCE_THRESHOLD,
    )
    chunks = list(result.chunks)

    # 3. assemble: context text and the citable id set from ONE decision.
    context, allowed_ids = assemble_with_sources(chunks)
    included = _budget_included_chunks(chunks, allowed_ids)

    # 4. generate. An empty context returns the ungrounded estimate without a call.
    estimate = await generate_estimate(query, context, source_ids=allowed_ids)

    # 5. verify citations: per-line report, not a boolean — it is what the UI and
    #    the audit trail read.
    citation_report = verify_citations(estimate, allowed_ids)

    sample = build_sample(
        item, estimate=estimate, chunks=included, citation_report=citation_report
    )
    sample["latency_ms"] = int(max(0.0, (time.perf_counter() - started) * 1000))
    sample["retrieved"] = len(chunks)
    sample["included"] = len(included)
    return sample


async def collect_all(items: list[dict], *, top_k: int = DEFAULT_TOP_K) -> list[dict]:
    """Collect every item **inside one event loop**.

    Deliberately not one ``asyncio.run`` per item: the SQLAlchemy async engine is
    cached per URL, so its pooled connections belong to the loop that created them
    (AGENTS.md gotcha 57 — the reason the Postgres tests use ``NullPool``). A
    second loop would reuse a closed connection and fail mid-run.
    """
    samples: list[dict] = []
    for item in items:
        print(f"[{item['id']}] collecting ...", file=sys.stderr)
        samples.append(await collect_one(item, top_k=top_k))
    return samples


# --- CLI --------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Collect RAGAS samples for the Session-11 golden generation set by "
            "running the real estimation chain. Collects only; scoring lives in "
            "scripts/score_ragas_s11.py."
        )
    )
    parser.add_argument(
        "--collect-only",
        dest="collect_only",
        type=Path,
        metavar="PATH",
        help="Write the collected samples to PATH as JSON and exit without scoring.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Collect only the first N golden queries (useful for a smoke run).",
    )
    parser.add_argument(
        "--top-k",
        dest="top_k",
        type=int,
        default=DEFAULT_TOP_K,
        help=f"Chunks retrieved per query (default {DEFAULT_TOP_K}, the golden set's k).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.collect_only is None:
        parser.error(
            "--collect-only PATH is required: this script only collects samples; "
            "score them with scripts/score_ragas_s11.py"
        )

    golden = load_golden()
    items = list(golden["queries"])
    if args.limit is not None:
        items = items[: max(0, args.limit)]

    samples = asyncio.run(collect_all(items, top_k=args.top_k))

    args.collect_only.parent.mkdir(parents=True, exist_ok=True)
    args.collect_only.write_text(
        json.dumps(samples, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Collected {len(samples)} sample(s) -> {args.collect_only}")
    for sample in samples:
        report = sample.get("citation_report") or {}
        print(
            f"  {sample['id']}: contexts={len(sample['contexts'])} "
            f"grounded_lines={report.get('grounded_lines', 0)} "
            f"dangling_lines={report.get('dangling_lines', 0)} "
            f"latency={sample.get('latency_ms', 0)} ms"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
