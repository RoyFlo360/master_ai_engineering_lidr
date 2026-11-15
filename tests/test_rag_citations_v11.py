"""Contract tests for the Session-11 citation verifier (QA-1).

``verify_citations`` replaces the old boolean ``check_citations``: instead of one
ok/not-ok flag it returns a ``CitationReport`` that a caller, a log line and the
Streamlit surface can all read. Three promises are pinned here:

* **Per line.** A line with ``grounded=False`` is ``insufficient``; a grounded
  line citing at least one id outside the retrieved set is ``dangling``; anything
  else is ``grounded``. Lines are walked in module → task order.
* **Both levels.** Estimate-level ``citations`` are checked too, so a fabricated
  id cannot hide by moving up a level.
* **Honest counts.** ``total_lines`` is the sum of the three statuses,
  ``verified_citations`` counts every resolved citation *occurrence*, and
  ``dangling_citations`` is the sorted, de-duplicated union of both levels.

Pure pydantic and plain sets: no LLM, no network, no database.
"""

from __future__ import annotations

from app.generation.rag import schemas as rag_schemas
from app.generation.rag import validation as rag_validation
from app.generation.rag.schemas import (
    Citation,
    EstimatedModule,
    EstimatedTask,
    GroundedEstimate,
)

EVIDENCE = "Authentication module: OAuth 2.0 flow delivered in 120 hours."


def source(chunk_id: int) -> rag_schemas.SourceReference:
    """One evidence reference; the document id is derived from the chunk id."""
    return rag_schemas.SourceReference(
        chunk_id=chunk_id,
        document_id=1_000 + chunk_id,
        evidence=EVIDENCE,
    )


def grounded_task(
    name: str, chunk_ids: list[int], *, hours: int = 40
) -> EstimatedTask:
    return EstimatedTask(
        name=name,
        estimated_hours=hours,
        grounded=True,
        sources=[source(chunk_id) for chunk_id in chunk_ids],
    )


def unsupported_task(name: str = "Mobile client") -> EstimatedTask:
    return EstimatedTask(
        name=name,
        rationale="No retrieved chunk covers a native mobile client.",
        grounded=False,
    )


def module(name: str, tasks: list[EstimatedTask]) -> EstimatedModule:
    return EstimatedModule(
        name=name,
        tasks=tasks,
        estimated_hours=sum(task.estimated_hours or 0 for task in tasks),
    )


def estimate(
    modules: list[EstimatedModule], citations: list[Citation] | None = None
) -> GroundedEstimate:
    citations = [] if citations is None else citations
    return GroundedEstimate(
        summary="Estimate built from the retrieved chunks.",
        modules=modules,
        total_hours=sum(item.estimated_hours for item in modules),
        citations=citations,
        confidence_pct=60,
        grounded=True,
    )


def verify(
    estimate_model: GroundedEstimate, retrieved: set[int]
) -> rag_validation.CitationReport:
    """Call the verifier through the module so each test can fail on its own."""
    return rag_validation.verify_citations(estimate_model, retrieved)


# --- the clean case ---------------------------------------------------------


def test_a_fully_retrieved_estimate_is_clean() -> None:
    report = verify(
        estimate(
            [
                module(
                    "Authentication",
                    [
                        grounded_task("OAuth flow", [1]),
                        grounded_task("Token rotation", [2]),
                    ],
                )
            ]
        ),
        {1, 2, 3},
    )

    assert (
        report.total_lines,
        report.grounded_lines,
        report.dangling_lines,
        report.insufficient_lines,
    ) == (2, 2, 0, 0)
    assert report.verified_citations == 2
    assert report.dangling_citations == []
    assert report.has_dangling is False


# --- a dangling line --------------------------------------------------------


def test_a_line_citing_an_unretrieved_chunk_is_dangling() -> None:
    report = verify(
        estimate(
            [module("Authentication", [grounded_task("OAuth flow", [1, 999])])]
        ),
        {1, 2},
    )

    line = report.lines[0]
    assert line.status == "dangling"
    assert line.cited_chunk_ids == [1, 999]
    assert line.dangling_chunk_ids == [999]
    assert report.dangling_citations == [999]
    assert report.has_dangling is True
    # Occurrence-level: the resolved citation still counts, the dangling one not.
    assert report.verified_citations == 1


# --- a dangling estimate-level citation ------------------------------------


def test_an_estimate_level_citation_is_checked_too() -> None:
    report = verify(
        estimate(
            [module("Authentication", [grounded_task("OAuth flow", [1])])],
            citations=[
                Citation(chunk_id=1, claim="Supports the authentication line."),
                Citation(chunk_id=999, claim="Supports a line nobody retrieved."),
            ],
        ),
        {1},
    )

    assert report.dangling_lines == 0
    assert report.dangling_citations == [999]
    assert report.has_dangling is True
    assert report.verified_citations == 2


# --- an insufficient line ---------------------------------------------------


def test_a_line_without_evidence_is_insufficient() -> None:
    report = verify(
        estimate([module("Discovery", [unsupported_task()])]),
        {1},
    )

    line = report.lines[0]
    assert line.status == "insufficient"
    assert line.cited_chunk_ids == []
    assert (
        report.grounded_lines,
        report.dangling_lines,
        report.insufficient_lines,
    ) == (0, 0, 1)
    assert report.has_dangling is False


# --- an empty retrieval -----------------------------------------------------


def test_empty_retrieval_flags_every_cited_id() -> None:
    report = verify(
        estimate(
            [module("Authentication", [grounded_task("OAuth flow", [1, 2])])],
            citations=[Citation(chunk_id=3, claim="Estimate-level claim.")],
        ),
        set(),
    )

    assert report.dangling_citations == [1, 2, 3]
    assert report.lines[0].dangling_chunk_ids == [1, 2]
    assert report.verified_citations == 0
    assert report.has_dangling is True


# --- counts and ordering ----------------------------------------------------


def test_the_line_counts_add_up() -> None:
    report = verify(
        estimate(
            [
                module("Authentication", [grounded_task("OAuth flow", [1])]),
                module(
                    "Platform",
                    [
                        grounded_task("Token rotation", [999]),
                        unsupported_task("Mobile client"),
                    ],
                ),
            ]
        ),
        {1, 2},
    )

    assert report.total_lines == 3
    assert report.total_lines == (
        report.grounded_lines
        + report.dangling_lines
        + report.insufficient_lines
    )
    assert len(report.lines) == report.total_lines


def test_lines_follow_the_module_and_task_order() -> None:
    report = verify(
        estimate(
            [
                module(
                    "Authentication",
                    [grounded_task("OAuth flow", [1]), unsupported_task("MFA rollout")],
                ),
                module("Platform", [grounded_task("Token rotation", [2])]),
            ]
        ),
        {1, 2},
    )

    assert [
        (line.module, line.component, line.status) for line in report.lines
    ] == [
        ("Authentication", "OAuth flow", "grounded"),
        ("Authentication", "MFA rollout", "insufficient"),
        ("Platform", "Token rotation", "grounded"),
    ]


def test_dangling_ids_are_sorted_in_the_report() -> None:
    report = verify(
        estimate([module("Authentication", [grounded_task("OAuth flow", [999, 7])])]),
        set(),
    )

    assert report.dangling_citations == [7, 999]
    # The line keeps the citation order it was written in.
    assert report.lines[0].dangling_chunk_ids == [999, 7]


def test_a_dangling_id_cited_twice_is_reported_once() -> None:
    report = verify(
        estimate(
            [
                module(
                    "Authentication",
                    [
                        grounded_task("OAuth flow", [999]),
                        grounded_task("Token rotation", [999]),
                    ],
                )
            ],
            citations=[Citation(chunk_id=999, claim="Estimate-level claim.")],
        ),
        set(),
    )

    assert report.dangling_citations == [999]
    assert report.dangling_lines == 2


def test_verified_citations_counts_occurrences_not_distinct_ids() -> None:
    report = verify(
        estimate(
            [module("Authentication", [grounded_task("OAuth flow", [1, 1])])]
        ),
        {1},
    )

    assert report.verified_citations == 2


# --- the empty estimate -----------------------------------------------------


def test_an_estimate_without_modules_is_an_all_zero_report() -> None:
    empty = GroundedEstimate(
        summary="The retrieved context does not support any module.",
        modules=[],
        total_hours=0,
        citations=[],
        confidence_pct=0,
        grounded=False,
    )

    report = verify(empty, {1, 2})

    assert (
        report.total_lines,
        report.grounded_lines,
        report.dangling_lines,
        report.insufficient_lines,
        report.verified_citations,
    ) == (0, 0, 0, 0, 0)
    assert report.dangling_citations == []
    assert report.lines == []
    assert report.has_dangling is False
