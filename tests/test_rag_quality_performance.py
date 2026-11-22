"""Performance bounds for the quality layer (Session 12).

The point is not a benchmark — it is that the workload is *bounded*: one judge
call per estimate regardless of how many lines, and augmentation that grows at
most linearly. A per-line judge would pass every correctness test and triple the
bill, which is exactly the failure this file exists to catch.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.generation.rag.quality.augmentation import augment_chunks
from app.generation.rag.quality.hallucination import gate_estimate
from app.generation.rag.retrieval.schemas import RetrievedChunk
from app.generation.rag.schemas import (
    EstimatedModule,
    EstimatedTask,
    GroundedEstimate,
    JudgeVerdicts,
    LineVerdict,
    SourceReference,
)

USAGE = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2, "cost_usd": 0.0}


def _chunk(i: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=i, document_id=i, chunk_type="budget_component",
        content="Sentence one. Sentence two. Sentence three.", estimated_hours=400,
    )


def _estimate(n: int) -> GroundedEstimate:
    tasks = [
        EstimatedTask(
            name=f"t{i}", estimated_hours=400, grounded=True,
            sources=[SourceReference(chunk_id=1, document_id=1, evidence="e")],
        )
        for i in range(n)
    ]
    return GroundedEstimate(
        summary="s",
        modules=[EstimatedModule(name="M", tasks=tasks, estimated_hours=400 * n)],
        total_hours=400 * n,
        confidence_pct=80,
        grounded=True,
    )


class _CountingJudge:
    def __init__(self) -> None:
        self.calls = 0

    def complete_structured(self, **kwargs):
        self.calls += 1
        n = len(kwargs.get("_n", []))
        return JudgeVerdicts(verdicts=[]), dict(USAGE)


class _FixedJudge:
    def __init__(self, n: int) -> None:
        self.n = n
        self.calls = 0

    def complete_structured(self, **kwargs):
        self.calls += 1
        return (
            JudgeVerdicts(verdicts=[LineVerdict(line_index=i, entailed=True)
                                    for i in range(self.n)]),
            dict(USAGE),
        )


@pytest.mark.parametrize("n", [1, 5, 20])
def test_one_judge_call_per_estimate_regardless_of_line_count(n: int) -> None:
    judge = _FixedJudge(n)

    asyncio.run(gate_estimate(_estimate(n), [_chunk(1)], use_judge=True, wrapper=judge))

    assert judge.calls == 1


def test_no_judge_call_when_the_judge_is_off() -> None:
    judge = _CountingJudge()

    asyncio.run(gate_estimate(_estimate(10), [_chunk(1)], use_judge=False, wrapper=judge))

    assert judge.calls == 0


def test_augmenting_two_hundred_chunks_stays_under_a_ceiling() -> None:
    chunks = [_chunk(i) for i in range(200)]

    started = time.perf_counter()
    augment_chunks(chunks)
    elapsed = time.perf_counter() - started

    assert elapsed < 2.0


def test_augmentation_grows_at_most_linearly() -> None:
    """A quadratic pass would blow this ratio; linear work stays near 2x."""
    small = [_chunk(i) for i in range(100)]
    large = [_chunk(i) for i in range(200)]

    t0 = time.perf_counter()
    augment_chunks(small)
    small_time = time.perf_counter() - t0

    t0 = time.perf_counter()
    augment_chunks(large)
    large_time = time.perf_counter() - t0

    # Guard against a near-zero denominator on a very fast machine.
    assert large_time < max(small_time, 0.005) * 4.0
