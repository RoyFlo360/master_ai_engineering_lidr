"""Unit tests for the semantic hallucination gate (Session 12).

The gate has two halves: a deterministic numeric anchor (free) and a batched
judge (one LLM call per estimate). These tests pin both, and above all the
batching property — a per-line judge would be a cost bug.
"""

from __future__ import annotations

import asyncio

import pytest

from app.generation.rag.quality.hallucination import (
    _chunk_hours,
    gate_estimate,
    gate_line,
    numeric_anchor,
)
from app.generation.rag.retrieval.schemas import RetrievedChunk
from app.generation.rag.schemas import (
    EstimatedModule,
    EstimatedTask,
    GroundedEstimate,
    JudgeVerdicts,
    LineVerdict,
    SourceReference,
)

USAGE = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "cost_usd": 0.0}


def chunk(chunk_id: int, hours: float | None = None, content: str = "some evidence") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=chunk_id,
        chunk_type="budget_component",
        content=content,
        estimated_hours=hours,
    )


def grounded_line(name: str, hours: float, ids: tuple[int, ...] = (1,)) -> EstimatedTask:
    return EstimatedTask(
        name=name,
        estimated_hours=hours,
        grounded=True,
        sources=[SourceReference(chunk_id=i, document_id=i, evidence="e") for i in ids],
    )


def ungrounded_line(name: str) -> EstimatedTask:
    return EstimatedTask(
        name=name, estimated_hours=None, grounded=False, rationale="no evidence"
    )


def estimate(*tasks: EstimatedTask) -> GroundedEstimate:
    return GroundedEstimate(
        summary="A project.",
        modules=[EstimatedModule(name="M", tasks=list(tasks), estimated_hours=sum(
            int(t.estimated_hours or 0) for t in tasks
        ))],
        total_hours=sum(int(t.estimated_hours or 0) for t in tasks),
        confidence_pct=70,
        grounded=True,
    )


class FakeJudge:
    """Answers ``JudgeVerdicts`` with a fixed entailment result per line."""

    def __init__(self, entailed: bool = True, *, raise_on_call: bool = False) -> None:
        self.entailed = entailed
        self.raise_on_call = raise_on_call
        self.calls: list[dict] = []
        self.expected = 0

    def complete_structured(self, **kwargs):
        if self.raise_on_call:
            raise AssertionError("the judge must not be called")
        self.calls.append(kwargs)
        assert kwargs["response_model"] is JudgeVerdicts
        verdicts = [
            LineVerdict(line_index=i, entailed=self.entailed, reason="r")
            for i in range(self.expected)
        ]
        return JudgeVerdicts(verdicts=verdicts), dict(USAGE)


# --- _chunk_hours ----------------------------------------------------------


def test_chunk_hours_prefers_the_contract_field() -> None:
    assert _chunk_hours(chunk(1, hours=420)) == 420.0


def test_chunk_hours_falls_back_to_the_frozen_text_template() -> None:
    assert _chunk_hours(chunk(1, hours=None, content="Description: x\nEstimated hours: 315")) == 315.0


def test_chunk_hours_is_none_when_neither_source_has_a_figure() -> None:
    assert _chunk_hours(chunk(1, hours=None, content="no figure here")) is None


# --- numeric_anchor --------------------------------------------------------


def test_anchor_is_the_median_of_the_cited_chunks_hours() -> None:
    line = grounded_line("x", 430, ids=(1, 2))
    chunks = {1: chunk(1, hours=400), 2: chunk(2, hours=440)}

    assert numeric_anchor(line, chunks) == pytest.approx(420.0)


def test_anchor_is_none_when_no_cited_chunk_carries_hours() -> None:
    line = grounded_line("x", 430, ids=(1,))
    chunks = {1: chunk(1, hours=None, content="no hours")}

    assert numeric_anchor(line, chunks) is None


def test_anchor_ignores_ids_that_were_not_retrieved() -> None:
    line = grounded_line("x", 430, ids=(1, 999))
    chunks = {1: chunk(1, hours=400)}

    assert numeric_anchor(line, chunks) == pytest.approx(400.0)


# --- gate_line -------------------------------------------------------------


def test_gate_line_accepts_a_line_inside_the_tolerance_band() -> None:
    line = grounded_line("x", 430, ids=(1,))

    assert gate_line(line, {1: chunk(1, hours=400)}, tolerance=0.5).status == "grounded"


def test_gate_line_degrades_a_line_outside_the_tolerance_band() -> None:
    line = grounded_line("x", 1000, ids=(1,))
    gate = gate_line(line, {1: chunk(1, hours=400)}, tolerance=0.5)

    assert gate.status == "degraded"
    assert gate.reason


def test_gate_line_marks_an_ungrounded_line_insufficient() -> None:
    gate = gate_line(ungrounded_line("x"), {}, tolerance=0.5)

    assert gate.status == "insufficient"


def test_gate_line_without_an_anchor_defers_to_the_judge() -> None:
    line = grounded_line("x", 1000, ids=(1,))

    assert gate_line(line, {1: chunk(1, hours=None, content="none")}, tolerance=0.5).status == "grounded"


# --- gate_estimate ---------------------------------------------------------


def test_gate_without_the_judge_makes_no_llm_call() -> None:
    judge = FakeJudge(raise_on_call=True)

    report = asyncio.run(
        gate_estimate(estimate(grounded_line("a", 400)), [chunk(1, hours=400)],
                      use_judge=False, wrapper=judge)
    )

    assert report.total_lines == 1
    assert judge.calls == []


@pytest.mark.parametrize("n", [1, 5, 20])
def test_gate_calls_the_judge_exactly_once_regardless_of_line_count(n: int) -> None:
    lines = [grounded_line(f"t{i}", 400, ids=(1,)) for i in range(n)]
    judge = FakeJudge(entailed=True)
    judge.expected = n

    report = asyncio.run(gate_estimate(estimate(*lines), [chunk(1, hours=400)], wrapper=judge))

    assert len(judge.calls) == 1


def test_a_judge_rejection_degrades_the_line() -> None:
    judge = FakeJudge(entailed=False)
    judge.expected = 1

    report = asyncio.run(
        gate_estimate(estimate(grounded_line("a", 400)), [chunk(1, hours=400)], wrapper=judge)
    )

    assert report.degraded_lines == 1
    assert report.has_degraded


def test_report_counts_add_up() -> None:
    lines = [grounded_line("a", 400), ungrounded_line("b"), grounded_line("c", 999)]
    judge = FakeJudge(entailed=True)
    judge.expected = 2

    report = asyncio.run(gate_estimate(estimate(*lines), [chunk(1, hours=400)], wrapper=judge))

    assert report.total_lines == 3
    assert report.total_lines == (
        report.grounded_lines + report.degraded_lines + report.insufficient_lines
    )
    assert report.insufficient_lines == 1
