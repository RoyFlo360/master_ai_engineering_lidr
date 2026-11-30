"""Contradiction synthesis boundaries (``quality/synthesis.py``).

Pure function, so pure tests: every branch pinned with no fake, no client.
"""

from __future__ import annotations

from app.generation.rag.quality.synthesis import synthesize_range


def test_a_single_value_never_contradicts() -> None:
    assert synthesize_range([40]) is None


def test_identical_values_never_contradict() -> None:
    assert synthesize_range([40, 40, 40]) is None


def test_agreeing_values_return_none() -> None:
    # tight spread: CV ~0.03, well under 0.35
    assert synthesize_range([40, 41, 42]) is None


def test_contradicting_values_return_a_range() -> None:
    result = synthesize_range([20, 200])
    assert result is not None
    assert (result.low, result.high) == (20, 200)
    assert result.point == 110
    assert "variation" in result.reason


def test_the_threshold_is_a_parameter() -> None:
    # A spread that is contradictory at 0.10 but clean at 0.90.
    hours = [30, 40, 50]
    assert synthesize_range(hours, contradiction_threshold=0.10) is not None
    assert synthesize_range(hours, contradiction_threshold=0.90) is None


def test_zero_mean_returns_none() -> None:
    assert synthesize_range([0, 0]) is None
