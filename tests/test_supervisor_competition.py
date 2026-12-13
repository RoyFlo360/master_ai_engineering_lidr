"""The competition pattern (spec 031, Track 0): two estimators disagree, on purpose.

Where `estimate_generator` produces ONE consolidated number, this runs TWO estimators
with substantively different priors and then a synthesizer that turns their
disagreement into information.

`compute_divergence` is PURE ARITHMETIC — the model never judges how far apart the two
are, because "how uncertain is this project" must be reproducible and unit-testable. The
synthesizer is explicitly forbidden from averaging: it returns a range.

Hours, not engineer-days: the repo's unit throughout.
"""

from __future__ import annotations

import asyncio

import pytest

from app.domain.graph.supervisor import competition as cp


def test_building_the_subgraph_yields_the_fan_out_shape() -> None:
    graph = cp.build_competition_subgraph()
    nodes = {n for n in graph.get_graph().nodes if n not in {"__start__", "__end__"}}
    assert nodes == {"conservative_estimator", "aggressive_estimator", "synthesizer"}


def test_both_estimators_start_in_parallel_from_start() -> None:
    graph = cp.build_competition_subgraph()
    edges = {(e.source, e.target) for e in graph.get_graph().edges}
    assert ("__start__", "conservative_estimator") in edges
    assert ("__start__", "aggressive_estimator") in edges
    # Both converge on the synthesizer: that is the fan-in.
    assert ("conservative_estimator", "synthesizer") in edges
    assert ("aggressive_estimator", "synthesizer") in edges


# --------------------------------------------------------------------------- #
# compute_divergence — pure arithmetic, no model, no clock                    #
# --------------------------------------------------------------------------- #
def test_divergence_of_two_proposals_reports_low_high_spread_and_ratio() -> None:
    result = cp.compute_divergence(
        [{"total_hours": 100}, {"total_hours": 150}]
    )
    assert result["low"] == 100
    assert result["high"] == 150
    assert result["spread"] == 50
    assert result["ratio"] == pytest.approx(0.4)  # 50 / 125
    assert result["level"] == "medium"


def test_divergence_is_asymmetric_input_order_independent() -> None:
    forward = cp.compute_divergence([{"total_hours": 100}, {"total_hours": 150}])
    backward = cp.compute_divergence([{"total_hours": 150}, {"total_hours": 100}])
    assert forward == backward


def test_a_wide_spread_is_high_divergence() -> None:
    result = cp.compute_divergence([{"total_hours": 100}, {"total_hours": 300}])
    assert result["level"] == "high"
    assert result["ratio"] >= 0.5


def test_a_narrow_spread_is_low_divergence() -> None:
    result = cp.compute_divergence([{"total_hours": 100}, {"total_hours": 105}])
    assert result["level"] == "low"
    assert result["ratio"] < 0.2


def test_one_proposal_has_no_divergence() -> None:
    result = cp.compute_divergence([{"total_hours": 100}])
    assert result["spread"] == 0
    assert result["ratio"] == 0.0
    assert result["level"] == "low"


def test_no_proposals_is_zero_and_total() -> None:
    result = cp.compute_divergence([])
    assert result == {"low": 0, "high": 0, "spread": 0, "ratio": 0.0, "level": "low"}


def test_proposals_missing_a_total_are_ignored() -> None:
    result = cp.compute_divergence([{"total_hours": 100}, {"stance": "x"}, {"total_hours": 200}])
    assert result["low"] == 100
    assert result["high"] == 200


def test_identical_totals_have_zero_ratio_no_division_error() -> None:
    result = cp.compute_divergence([{"total_hours": 0}, {"total_hours": 0}])
    assert result["ratio"] == 0.0
    assert result["spread"] == 0


# --------------------------------------------------------------------------- #
# The synthesizer must produce a range, never an average                      #
# --------------------------------------------------------------------------- #
def test_the_synthesized_schema_has_a_low_and_high_but_no_average_field() -> None:
    fields = set(cp.SynthesizedEstimate.model_fields)
    assert {"low", "high", "assumptions", "open_questions", "confidence", "reasoning"} <= fields
    assert "average" not in fields
    assert "total_hours" not in fields


def test_a_synthesis_can_be_built_with_a_valid_range() -> None:
    synthesis = cp.SynthesizedEstimate(
        low=100,
        high=160,
        assumptions=["reuse is real"],
        open_questions=["is the API stable?"],
        confidence="medium",
        reasoning="bracket, not an average",
    )
    assert synthesis.low <= synthesis.high


def test_a_synthesis_with_low_above_high_is_rejected() -> None:
    with pytest.raises(Exception):
        cp.SynthesizedEstimate(
            low=200, high=100, confidence="low", reasoning="inverted"
        )


# --------------------------------------------------------------------------- #
# The estimate node body is swappable by name, and the divergence penalty    #
# is a pure fold over the confidence the gate reads                           #
# --------------------------------------------------------------------------- #
def test_the_divergence_penalty_lowers_confidence_but_never_below_zero() -> None:
    from app.domain.graph.supervisor.agents import _apply_divergence_penalty

    assert _apply_divergence_penalty(0.9, {"ratio": 1.0}) < 0.9
    assert _apply_divergence_penalty(0.1, {"ratio": 5.0}) >= 0.0


def test_no_divergence_leaves_confidence_untouched() -> None:
    from app.domain.graph.supervisor.agents import _apply_divergence_penalty

    assert _apply_divergence_penalty(0.73, None) == 0.73
    assert _apply_divergence_penalty(0.73, {"ratio": 0.0}) == 0.73


def test_the_penalty_scales_with_the_ratio() -> None:
    from app.domain.graph.supervisor.agents import _apply_divergence_penalty

    small = _apply_divergence_penalty(0.9, {"ratio": 0.1})
    large = _apply_divergence_penalty(0.9, {"ratio": 0.9})
    assert large < small < 0.9


def test_the_divergence_penalty_never_exceeds_one() -> None:
    from app.domain.graph.supervisor.agents import _apply_divergence_penalty

    assert _apply_divergence_penalty(1.0, {"ratio": 0.0}) == 1.0
