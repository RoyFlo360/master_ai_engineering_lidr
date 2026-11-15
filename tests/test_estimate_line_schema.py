"""Contract tests for the per-line citation schema (Session 11, QA-1).

Session 11 turns every line of the estimate into an *evidence claim*: a line is
either **grounded** — sized from a retrieved chunk whose text it quotes verbatim —
or explicitly **unsupported**, in which case it carries no hours at all. The rules
live in the pydantic validator on ``EstimatedTask``, so a line that invents hours
for evidence nobody retrieved is rejected before any caller sees it.

The four validator rules pinned here:

1. ``grounded=True`` with no sources is rejected.
2. ``grounded=False`` with sources is rejected.
3. ``grounded=False`` with hours is rejected.
4. ``grounded=True`` with hours and at least one source is valid.

New symbols (``SourceReference``, ``MAX_EVIDENCE_CHARS``) are reached through
``app.generation.rag.schemas`` by module attribute instead of a direct ``from ...
import``: while the contract is unimplemented a direct import would turn this whole
file into one collection error, and each rule should fail on its own assertion.

Pure pydantic: no provider, no network, no database.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.generation.rag import schemas as rag_schemas
from app.generation.rag.schemas import EstimatedModule, EstimatedTask, GroundedEstimate

#: A plausible verbatim span: evidence must be copied, not paraphrased.
EVIDENCE = "Authentication module: OAuth 2.0 flow delivered in 120 hours."


def source(
    chunk_id: int = 1,
    document_id: int = 101,
    evidence: str = EVIDENCE,
) -> rag_schemas.SourceReference:
    """One evidence reference, the way a grounded line must carry it."""
    return rag_schemas.SourceReference(
        chunk_id=chunk_id,
        document_id=document_id,
        evidence=evidence,
    )


def grounded_task(**overrides: object) -> EstimatedTask:
    """A valid grounded line that fits the 120-hour evidence above."""
    fields: dict[str, object] = {
        "name": "OAuth 2.0 flow",
        "estimated_hours": 120,
        "rationale": "Two sprints of authentication work, as the chunk states.",
        "grounded": True,
        "sources": [source()],
    }
    fields.update(overrides)
    return EstimatedTask(**fields)


# --- the evidence cap and the SourceReference shape -------------------------


def test_max_evidence_chars_is_the_documented_cap() -> None:
    assert rag_schemas.MAX_EVIDENCE_CHARS == 1000


def test_a_source_requires_both_ids_and_a_non_optional_evidence_span() -> None:
    required = {
        name
        for name, field in rag_schemas.SourceReference.model_fields.items()
        if field.is_required()
    }

    assert required == {"chunk_id", "document_id", "evidence"}


# --- a valid grounded line --------------------------------------------------


def test_a_grounded_line_with_hours_and_one_source_is_valid() -> None:
    task = grounded_task()

    assert task.grounded is True
    assert task.estimated_hours == 120
    assert [reference.chunk_id for reference in task.sources] == [1]
    assert task.sources[0].document_id == 101


def test_a_grounded_line_round_trips_through_the_model() -> None:
    task = grounded_task(
        sources=[source(chunk_id=7, document_id=1007, evidence="Token rotation: 40 hours.")]
    )

    restored = EstimatedTask.model_validate(task.model_dump())

    assert restored == task
    assert restored.sources[0].evidence == "Token rotation: 40 hours."


# --- a valid ungrounded line ------------------------------------------------


def test_an_ungrounded_line_has_no_hours_and_a_rationale() -> None:
    task = EstimatedTask(
        name="Mobile client",
        rationale="No retrieved chunk covers a native mobile client.",
        grounded=False,
    )

    assert task.estimated_hours is None
    assert task.sources == []
    assert task.rationale == "No retrieved chunk covers a native mobile client."


def test_a_task_defaults_to_ungrounded_with_no_hours() -> None:
    task = EstimatedTask(name="Discovery")

    assert task.grounded is False
    assert task.estimated_hours is None
    assert task.sources == []


def test_the_sources_default_is_not_shared_between_tasks() -> None:
    first = EstimatedTask(name="Discovery")
    second = EstimatedTask(name="Discovery")

    first.sources.append(source())

    assert second.sources == []


# --- the four validator rules ----------------------------------------------


def test_grounded_without_sources_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EstimatedTask(name="OAuth 2.0 flow", estimated_hours=120, grounded=True)


def test_ungrounded_with_sources_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EstimatedTask(
            name="OAuth 2.0 flow",
            rationale="No evidence needed.",
            grounded=False,
            sources=[source()],
        )


def test_ungrounded_with_hours_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EstimatedTask(
            name="Mobile client",
            estimated_hours=80,
            rationale="No retrieved chunk covers a native mobile client.",
            grounded=False,
        )


# --- evidence and hour bounds ----------------------------------------------


def test_evidence_cannot_be_empty() -> None:
    with pytest.raises(ValidationError):
        source(evidence="")


def test_evidence_at_the_cap_is_accepted() -> None:
    task = grounded_task(
        sources=[source(evidence="x" * rag_schemas.MAX_EVIDENCE_CHARS)]
    )

    assert len(task.sources[0].evidence) == rag_schemas.MAX_EVIDENCE_CHARS


def test_evidence_over_the_cap_is_rejected() -> None:
    with pytest.raises(ValidationError):
        source(evidence="x" * (rag_schemas.MAX_EVIDENCE_CHARS + 1))


@pytest.mark.parametrize("hours", [-1, 10_001])
def test_hours_stay_inside_their_bounds(hours: int) -> None:
    with pytest.raises(ValidationError):
        grounded_task(estimated_hours=hours)


# --- the surrounding models keep their shape --------------------------------


def test_a_module_and_estimate_carry_both_kinds_of_line() -> None:
    module = EstimatedModule(
        name="Authentication",
        tasks=[
            grounded_task(),
            EstimatedTask(
                name="Mobile client",
                rationale="No retrieved chunk covers a native mobile client.",
                grounded=False,
            ),
        ],
        estimated_hours=120,
    )
    estimate = GroundedEstimate(
        summary="Authentication backend, 120 hours from the retrieved chunks.",
        modules=[module],
        total_hours=120,
        confidence_pct=70,
        grounded=True,
    )

    restored = GroundedEstimate.model_validate(estimate.model_dump())

    assert restored == estimate
    assert restored.modules[0].tasks[1].estimated_hours is None
