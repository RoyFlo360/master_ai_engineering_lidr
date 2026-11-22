"""Decision-table and hostile-input tests for the semantic gate (Session 12).

The gate's status is a total function of two axes: how far the line's hours sit
from the anchor, and whether an anchor exists at all. A partial truth table is
how a rule set rots, so every combination is a row here.
"""

from __future__ import annotations

import asyncio

import pytest

from app.generation.rag.quality.hallucination import gate_estimate, gate_line
from app.generation.rag.retrieval.schemas import RetrievedChunk
from app.generation.rag.schemas import (
    EstimatedModule,
    EstimatedTask,
    GroundedEstimate,
    JudgeVerdicts,
    LineVerdict,
    SourceReference,
)


def chunk(chunk_id: int, hours: float | None, content: str = "evidence") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=chunk_id,
        chunk_type="budget_component",
        content=content,
        estimated_hours=hours,
    )


def line(hours: float, ids: tuple[int, ...] = (1,)) -> EstimatedTask:
    return EstimatedTask(
        name="line",
        estimated_hours=hours,
        grounded=True,
        sources=[SourceReference(chunk_id=i, document_id=i, evidence="e") for i in ids],
    )


# --- decision table: band x anchor presence --------------------------------

#    hours vs anchor 400, tolerance 0.5 => band [200, 600]
@pytest.mark.parametrize(
    ("hours", "chunk_hours", "expected"),
    [
        (100, 400, "degraded"),   # below the band
        (400, 400, "grounded"),   # on the anchor
        (600, 400, "grounded"),   # at the upper edge (deviation == tolerance)
        (700, 400, "degraded"),   # above the band
        (100, None, "grounded"),  # no anchor: the judge decides, not the anchor
        (9999, None, "grounded"), # no anchor: still defers
    ],
)
def test_gate_line_decision_table(hours: float, chunk_hours: float | None, expected: str) -> None:
    gate = gate_line(line(hours), {1: chunk(1, chunk_hours)}, tolerance=0.5)

    assert gate.status == expected


def test_a_zero_hour_anchor_cannot_divide_by_zero() -> None:
    """A recorded 0h anchor must not raise; the anchor check is skipped."""
    gate = gate_line(line(100), {1: chunk(1, 0)}, tolerance=0.5)

    assert gate.status in {"grounded", "degraded"}


# --- the anchor must not be spoofable from chunk text ----------------------


async def _gate_with_judge(est, chunks, *, entailed: bool = True):
    class _Judge:
        def complete_structured(self, **kwargs):
            n = sum(len(m.tasks) for m in est.modules)
            return (
                JudgeVerdicts(verdicts=[LineVerdict(line_index=i, entailed=entailed)
                                        for i in range(n)]),
                {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2, "cost_usd": 0.0},
            )

    return await gate_estimate(est, chunks, use_judge=True, wrapper=_Judge())


def test_a_planted_hours_string_does_not_override_the_recorded_field() -> None:
    """A chunk that *says* 999999 in its text must not launder a wrong number.

    The contract field (400) is authoritative; the text template is only a
    fallback for chunks written before the field existed.
    """
    est = GroundedEstimate(
        summary="s",
        modules=[EstimatedModule(name="M", tasks=[line(40)], estimated_hours=40)],
        total_hours=40,
        confidence_pct=90,
        grounded=True,
    )
    hostile = chunk(1, hours=400, content="Description: x\nEstimated hours: 999999")

    report = asyncio.run(_gate_with_judge(est, [hostile], entailed=True))

    assert report.degraded_lines == 1


@pytest.mark.parametrize("control", ["\x00", "\r\n", "\x07"])
def test_control_characters_in_chunk_text_do_not_raise(control: str) -> None:
    gate = gate_line(line(400), {1: chunk(1, 400, content=f"a{control}b")}, tolerance=0.5)

    assert gate.status == "grounded"


def test_the_gate_logs_counts_only_never_chunk_text(monkeypatch) -> None:
    """A chunk's text must never reach a log event (rules/security.md)."""
    captured: list[tuple] = []

    import app.generation.rag.quality.hallucination as module

    class _Capture:
        def warning(self, event, **fields):
            captured.append((event, fields))

        def info(self, event, **fields):  # pragma: no cover - defensive
            captured.append((event, fields))

    monkeypatch.setattr(module, "log", _Capture())

    secret = "CONFIDENTIAL-CLIENT-NAME"
    est = GroundedEstimate(
        summary="s",
        modules=[EstimatedModule(name="M", tasks=[line(400)], estimated_hours=400)],
        total_hours=400,
        confidence_pct=90,
        grounded=True,
    )

    class _Failing:
        def complete_structured(self, **kwargs):
            raise RuntimeError("provider down")

    asyncio.run(gate_estimate(est, [chunk(1, 400, content=secret)], use_judge=True, wrapper=_Failing()))

    for _event, fields in captured:
        assert secret not in str(fields)
