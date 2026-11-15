#!/usr/bin/env python3
"""Session 11 — citation-verification acceptance demo.

Part 1 of the brief has three acceptance criteria, and this script is how they are
demonstrated on demand:

1. every ``grounded=True`` line cites at least one real, retrieved source;
2. a **dangling** citation (an id that was never in the retrieved context) is
   detected;
3. a line with no supporting evidence is flagged as insufficient — it carries no
   hours and no invented figure.

Two modes:

* ``--offline`` (default) — no network, no provider, no database. Builds one
  estimate with a planted dangling id and an insufficient line, runs the real
  ``verify_citations`` over it and prints the three-criterion table with
  ``ACCEPTANCE: PASS``/``FAIL`` and a matching exit code. This is the reproducible
  demo: it exercises the production verifier, not a copy of its logic.
* ``--live`` — runs the real chain (``estimate_from_transcript``) for a transcript
  and prints the ``CitationReport`` it actually produced. Needs a live
  Postgres/vector store, an ingested corpus and provider keys. Its output is what
  goes into ``session11_report.md``; nothing is hand-adjusted.

Usage::

    uv run python scripts/demo_verify_citations_s11.py
    uv run python scripts/demo_verify_citations_s11.py --live
    uv run python scripts/demo_verify_citations_s11.py --live --transcript-file brief.txt
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: The ids the fixture claims it was shown. ``999`` is the planted fabrication:
#: it is never in this set, which is exactly the failure the verifier must catch.
RETRIEVED_IDS = {101, 102}

#: Fallback transcript for ``--live``; long enough to clear the route's 100-char
#: minimum and shaped like a real client brief.
DEFAULT_TRANSCRIPT = (
    "Discovery call with a neobank. They need a mobile banking application with an "
    "OAuth 2.0 authentication backend, PSD2 open banking connectors to third-party "
    "banks, strong customer authentication on logins and payments, and a transaction "
    "ledger that records every movement. Push and email notifications for "
    "transactions are also in scope. The stack is a Python backend with a React "
    "Native app. PSD2 compliance is non-negotiable: this is the regulated EU "
    "financial sector."
)


def build_fixture_estimate():
    """An estimate carrying all three line kinds, built from the real schema.

    Imported lazily so ``--help`` works even in a broken environment.
    """
    from app.generation.rag.schemas import (
        EstimatedModule,
        EstimatedTask,
        GroundedEstimate,
        SourceReference,
    )

    def evidence(chunk_id: int, document_id: int, span: str) -> SourceReference:
        return SourceReference(chunk_id=chunk_id, document_id=document_id, evidence=span)

    return GroundedEstimate(
        summary=(
            "Mobile banking backend with OAuth 2.0, PSD2 connectors and a transaction "
            "ledger, sized from two historical budgets. One line has no supporting "
            "evidence and is reported as insufficient rather than guessed."
        ),
        modules=[
            EstimatedModule(
                name="Authentication & SCA",
                estimated_hours=240,
                tasks=[
                    EstimatedTask(
                        name="OAuth 2.0 backend",
                        estimated_hours=120,
                        rationale="The retrieved budget records this component at 120 h.",
                        grounded=True,
                        sources=[
                            evidence(
                                101,
                                1,
                                "OAuth 2.0 authentication backend — 120 hours.",
                            )
                        ],
                    ),
                    EstimatedTask(
                        name="Strong customer authentication",
                        estimated_hours=120,
                        rationale="PSD2 connectors priced at 160 h; SCA is a slice.",
                        grounded=True,
                        sources=[
                            evidence(
                                102,
                                1,
                                "PSD2 open banking connectors — 160 hours.",
                            )
                        ],
                    ),
                ],
            ),
            EstimatedModule(
                name="Transaction ledger",
                estimated_hours=140,
                tasks=[
                    # The planted dangling citation: a real-looking line whose id
                    # was never retrieved. This is "a hallucination wearing the
                    # costume of rigor".
                    EstimatedTask(
                        name="Transaction ledger service",
                        estimated_hours=140,
                        rationale="Cited a ledger component from a budget never retrieved.",
                        grounded=True,
                        sources=[
                            evidence(
                                999,
                                9,
                                "Transaction ledger — 140 hours.",
                            )
                        ],
                    ),
                ],
            ),
            EstimatedModule(
                name="Regulatory reporting",
                estimated_hours=0,
                tasks=[
                    EstimatedTask(
                        name="BaFin reporting export",
                        rationale=(
                            "No retrieved budget covers a regulatory reporting export; "
                            "the effort is not estimated here."
                        ),
                        grounded=False,
                    )
                ],
            ),
        ],
        total_hours=380,
        citations=[],
        confidence_pct=55,
        grounded=True,
    )


def _print_report(estimate, report) -> None:
    """Print the per-line table and the aggregate counts."""
    print("=== Citation verification report ===")
    print(
        f"lines: {report.total_lines}  grounded: {report.grounded_lines}  "
        f"dangling: {report.dangling_lines}  insufficient: {report.insufficient_lines}"
    )
    print(f"verified citations: {report.verified_citations}")
    print(f"dangling citations: {report.dangling_citations}")
    print()
    header = f"{'module':<26} {'line':<30} {'status':<13} cited -> dangling"
    print(header)
    print("-" * len(header))
    hours_by_line = {
        (module.name, task.name): task.estimated_hours
        for module in estimate.modules
        for task in module.tasks
    }
    for line in report.lines:
        hours = hours_by_line.get((line.module, line.component))
        hours_text = "null" if hours is None else str(hours)
        cited = line.cited_chunk_ids or "[]"
        dangling = line.dangling_chunk_ids or "-"
        print(
            f"{line.module[:26]:<26} {line.component[:30]:<30} "
            f"{line.status:<13} {cited} -> {dangling}    hours={hours_text}"
        )


def _acceptance_criteria(estimate, report) -> list[tuple[str, bool, str]]:
    """The brief's three acceptance criteria, evaluated on a real report."""
    grounded_lines = [line for line in report.lines if line.status == "grounded"]
    ungrounded_with_hours = [
        task.name
        for module in estimate.modules
        for task in module.tasks
        if not task.grounded and task.estimated_hours is not None
    ]
    return [
        (
            "grounded lines cite a real retrieved source",
            bool(grounded_lines)
            and all(not line.dangling_chunk_ids for line in grounded_lines),
            f"{len(grounded_lines)} grounded line(s), none dangling",
        ),
        (
            "a planted dangling citation is detected",
            report.has_dangling and 999 in report.dangling_citations,
            f"dangling_citations={report.dangling_citations}",
        ),
        (
            "a line without evidence is flagged insufficient, with no hours",
            any(line.status == "insufficient" for line in report.lines)
            and not ungrounded_with_hours,
            f"insufficient={report.insufficient_lines}, "
            f"ungrounded-with-hours={ungrounded_with_hours or '[]'}",
        ),
    ]


def run_offline() -> int:
    """Verify the fixture with the production verifier and gate on the criteria."""
    from app.generation.rag.validation import verify_citations

    estimate = build_fixture_estimate()
    report = verify_citations(estimate, RETRIEVED_IDS)

    _print_report(estimate, report)
    print()

    criteria = _acceptance_criteria(estimate, report)

    for name, ok, detail in criteria:
        print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")

    passed = all(ok for _name, ok, _detail in criteria)
    print()
    print(f"ACCEPTANCE: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


async def run_live(transcript: str) -> int:
    """Run the real chain and print the report it produced."""
    from app.generation.rag.schemas import EstimateFromTranscriptRequest
    from app.generation.rag.orchestrator import estimate_from_transcript

    response = await estimate_from_transcript(
        EstimateFromTranscriptRequest(transcript=transcript)
    )
    report = response.citation_report

    _print_report(response.estimate, report)
    print()
    print(f"retrieved chunks: {response.retrieved}")
    print(f"validation retries: {response.validation_retries}")
    print(f"confidence_pct: {response.estimate.confidence_pct}")
    print(f"grounded: {response.estimate.grounded}")
    print()
    print("=== Machine-readable report (paste into session11_report.md) ===")
    print(json.dumps(report.model_dump(), indent=2))
    return 0


def _load_transcript(path: str | None) -> str:
    if path is None:
        return DEFAULT_TRANSCRIPT
    text = Path(path).read_text(encoding="utf-8").strip()
    if len(text) < 100:
        raise SystemExit(
            f"{path} is {len(text)} characters; the endpoint requires at least 100."
        )
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the real chain instead of the offline fixture (needs a live stack).",
    )
    parser.add_argument(
        "--transcript-file",
        default=None,
        help="File holding the transcript for --live; defaults to a built-in brief.",
    )
    args = parser.parse_args(argv)

    if args.live:
        return asyncio.run(run_live(_load_transcript(args.transcript_file)))
    return run_offline()


if __name__ == "__main__":
    raise SystemExit(main())
