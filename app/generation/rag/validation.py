"""Citation validation: every estimate *line* must rest on evidence it was shown.

Session 11 replaces the old boolean ``check_citations`` with a per-line report.
Referential integrity is necessary but insufficient on its own: a citation can be
real while the number beside it is invented, and a flat ``ok`` flag cannot say
*which* module or task is unsupported. :func:`verify_citations` therefore walks
``modules[].tasks[]`` and classifies every line as one of

* ``grounded`` — the line declares evidence and every cited id was retrieved;
* ``dangling`` — the line declares evidence but cites an id nobody retrieved;
* ``insufficient`` — the line is explicitly ungrounded (no sources, no hours).

Estimate-level ``citations`` are checked too, so a fabricated id cannot hide by
moving up a level.

Why this is a separate module: the verifier is pure and cheap, so it can be tested
without an LLM, a database or an HTTP client. The *policy* on a dangling id is not
pure — it costs a provider call — so it lives in the orchestrator:

1. ``verify_citations`` reports the offending ids (``dangling_citations``).
2. The orchestrator regenerates **once**, passing those ids to the prompt
   (``estimator.generate_estimate(..., invalid_citation_ids=...)``).
3. If the second estimate still has a dangling id, ``CitationValidationError`` is
   raised. A second invention is not a flake, it is a broken prompt, and
   returning it as if it were grounded would defeat the point of the report.

Import note: this module deliberately does **not** import ``schemas`` at runtime
(only under ``TYPE_CHECKING``). ``EstimateFromTranscriptResponse`` carries a
``CitationReport``, so ``schemas`` imports *this* module; a runtime import back
would close the cycle. The verifier only needs the attributes it walks, which is
also what keeps it usable with any estimate-shaped object.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # pragma: no cover - typing only, no runtime cycle
    from app.generation.rag.schemas import GroundedEstimate

#: One line of the report. ``component`` is the task name: the schema keeps
#: ``EstimatedTask.name`` rather than renaming it to ``component``.
LineStatus = Literal["grounded", "dangling", "insufficient"]


class LineCitation(BaseModel):
    """The verdict for one line of the estimate (one ``EstimatedTask``)."""

    module: str = Field(description="Owning module name, as the model emitted it.")
    component: str = Field(description="Task name inside that module.")
    status: LineStatus = Field(
        description="'insufficient' when the line is ungrounded, 'dangling' when a "
        "grounded line cites an id that was not retrieved, else 'grounded'."
    )
    cited_chunk_ids: list[int] = Field(
        default_factory=list,
        description="Every id the line cites, in citation order (not sorted).",
    )
    dangling_chunk_ids: list[int] = Field(
        default_factory=list,
        description="The cited ids that were not retrieved, in citation order.",
    )


class CitationReport(BaseModel):
    """Per-line citation verdict for one estimate, safe to log and to return.

    The four line counters partition ``total_lines``, which is what makes the
    report readable at a glance in the UI instead of a wall of ids.
    """

    total_lines: int = Field(default=0, ge=0)
    grounded_lines: int = Field(default=0, ge=0)
    dangling_lines: int = Field(default=0, ge=0)
    insufficient_lines: int = Field(default=0, ge=0)
    verified_citations: int = Field(
        default=0,
        ge=0,
        description="Every resolved citation *occurrence*, line-level plus "
        "estimate-level. A duplicate citation counts twice.",
    )
    dangling_citations: list[int] = Field(
        default_factory=list,
        description="Sorted, de-duplicated union of the line-level and "
        "estimate-level dangling ids. Empty when the estimate is clean.",
    )
    lines: list[LineCitation] = Field(default_factory=list)

    @property
    def has_dangling(self) -> bool:
        """True when any citation — line or estimate level — was invented.

        Derived rather than stored: a stored flag could disagree with
        ``dangling_citations`` after a partial edit, and the orchestrator's retry
        decision must not be able to drift from the ids it names.
        """
        return bool(self.dangling_citations)


def _status_for(*, grounded: bool, line_dangling: list[int]) -> LineStatus:
    """Classify one line: ungrounded beats dangling beats grounded."""
    if not grounded:
        return "insufficient"
    if line_dangling:
        return "dangling"
    return "grounded"


def verify_citations(
    estimate: GroundedEstimate, retrieved_chunk_ids: set[int]
) -> CitationReport:
    """Compare an estimate with the chunk ids that actually reached the prompt.

    Args:
        estimate: The generated estimate.
        retrieved_chunk_ids: Ids present in the prompt context
            (``context_assembler.sources_of(chunks)``).

    Returns:
        A :class:`CitationReport` whose counters partition ``total_lines`` and
        whose ``dangling_citations`` names every invented id, sorted. An empty
        estimate yields an all-zero report.
    """
    lines: list[LineCitation] = []
    grounded_lines = 0
    dangling_lines = 0
    insufficient_lines = 0
    verified_citations = 0
    dangling_ids: set[int] = set()

    for module in estimate.modules:
        for task in module.tasks:
            cited = [source.chunk_id for source in task.sources]
            line_dangling = [
                chunk_id for chunk_id in cited if chunk_id not in retrieved_chunk_ids
            ]
            status = _status_for(grounded=task.grounded, line_dangling=line_dangling)

            if status == "grounded":
                grounded_lines += 1
            elif status == "dangling":
                dangling_lines += 1
            else:
                insufficient_lines += 1

            # Occurrence-level accounting: an id cited twice by the same line was
            # still resolved twice, and the count is what the log line reports.
            verified_citations += sum(
                1 for chunk_id in cited if chunk_id in retrieved_chunk_ids
            )
            dangling_ids.update(line_dangling)

            lines.append(
                LineCitation(
                    module=module.name,
                    component=task.name,
                    status=status,
                    cited_chunk_ids=cited,
                    dangling_chunk_ids=line_dangling,
                )
            )

    for citation in estimate.citations:
        if citation.chunk_id in retrieved_chunk_ids:
            verified_citations += 1
        else:
            dangling_ids.add(citation.chunk_id)

    return CitationReport(
        total_lines=len(lines),
        grounded_lines=grounded_lines,
        dangling_lines=dangling_lines,
        insufficient_lines=insufficient_lines,
        verified_citations=verified_citations,
        dangling_citations=sorted(dangling_ids),
        lines=lines,
    )
