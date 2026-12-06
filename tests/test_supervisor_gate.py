"""The confidence-triggered human gate (spec 030, Level 2).

Session 13's gates pause UNCONDITIONALLY. This one pauses on a SIGNAL: the graph runs
unattended when the numbers are well grounded, and stops for a person exactly when they
are not. A gate that always fires is a form, not a control.

The split of responsibility matters: `coherence_validator` writes FACTS (`confidence`,
`out_of_range`, `grounded_components`); this module owns the VERDICT. That is what lets
the threshold move via configuration without touching the validator.
"""

from __future__ import annotations

import asyncio

import pytest

from app.config import Settings
from app.domain.graph.supervisor import gate as g


def _settings(monkeypatch, **kwargs):
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", **kwargs)
    monkeypatch.setattr(g, "get_settings", lambda: settings)
    return settings


def _healthy():
    return {
        "estimation_id": "e1",
        "confidence": 0.9,
        "out_of_range": False,
        "components": [{"name": "A", "category": "b"}, {"name": "B", "category": "b"}],
        "grounded_components": 2,
        "estimate": {"modules": [], "total_hours": 10, "confidence": "high"},
    }


# --------------------------------------------------------------------------- #
# The three trigger conditions — pure functions of state                      #
# --------------------------------------------------------------------------- #
def test_a_healthy_estimate_does_not_pause(monkeypatch) -> None:
    _settings(monkeypatch)
    assert g.review_reasons(_healthy()) == []
    assert g.needs_human_review(_healthy()) is False


def test_trigger_1_low_confidence(monkeypatch) -> None:
    _settings(monkeypatch)
    reasons = g.review_reasons(_healthy() | {"confidence": 0.4})
    assert len(reasons) == 1
    assert "0.40" in reasons[0] and "0.60" in reasons[0]


def test_trigger_2_out_of_historical_range(monkeypatch) -> None:
    _settings(monkeypatch)
    reasons = g.review_reasons(_healthy() | {"out_of_range": True})
    assert len(reasons) == 1
    assert "outside the plausible range" in reasons[0]


def test_trigger_3_no_precedent_in_budgets(monkeypatch) -> None:
    _settings(monkeypatch)
    reasons = g.review_reasons(_healthy() | {"grounded_components": 0})
    assert len(reasons) == 1
    assert "0/2" in reasons[0]


def test_all_three_conditions_report_separately(monkeypatch) -> None:
    _settings(monkeypatch)
    reasons = g.review_reasons(
        _healthy() | {"confidence": 0.1, "out_of_range": True, "grounded_components": 0}
    )
    assert len(reasons) == 3


def test_the_threshold_is_configurable(monkeypatch) -> None:
    _settings(monkeypatch, SUPERVISOR_CONFIDENCE_THRESHOLD=0.95)
    assert g.review_reasons(_healthy()) != []
    _settings(monkeypatch, SUPERVISOR_CONFIDENCE_THRESHOLD=0.5)
    assert g.review_reasons(_healthy() | {"confidence": 0.7}) == []


def test_confidence_of_none_does_not_trigger(monkeypatch) -> None:
    """A run that never reached the validator has no signal to judge — not 'low'."""
    _settings(monkeypatch)
    assert g.review_reasons(_healthy() | {"confidence": None}) == []


def test_the_grounded_ratio_floor_is_configurable(monkeypatch) -> None:
    _settings(monkeypatch, SUPERVISOR_MIN_GROUNDED_RATIO=0.9)
    assert g.review_reasons(_healthy() | {"grounded_components": 1}) != []


# --------------------------------------------------------------------------- #
# Folding the human's decision                                                #
# --------------------------------------------------------------------------- #
def test_approve_validates_the_estimate_untouched() -> None:
    estimate, status = g._apply_decision(_healthy(), {"decision": "approve"})
    assert status == "validated"
    assert estimate["total_hours"] == 10


def test_reject_keeps_the_estimate_as_evidence() -> None:
    estimate, status = g._apply_decision(_healthy(), {"decision": "reject"})
    assert status == "rejected"
    assert estimate["total_hours"] == 10, "a rejected estimate is evidence, not garbage"


def test_adjust_merges_overrides_and_rederives_the_total() -> None:
    state = _healthy() | {
        "estimate": {
            "modules": [
                {"name": "A", "tasks": [{"name": "t1", "estimated_hours": 10}]},
                {"name": "B", "tasks": [{"name": "t2", "estimated_hours": None}]},
            ],
            "total_hours": 10,
            "confidence": "medium",
        }
    }
    overrides = {
        "modules": [
            {"name": "A", "tasks": [{"name": "t1", "estimated_hours": 10}]},
            {"name": "B", "tasks": [{"name": "t2", "estimated_hours": 30}]},
        ]
    }
    estimate, status = g._apply_decision(
        state, {"decision": "adjust", "estimate_overrides": overrides}
    )
    assert status == "validated"
    assert estimate["total_hours"] == 40


# --------------------------------------------------------------------------- #
# The gate node itself                                                        #
# --------------------------------------------------------------------------- #
def test_the_gate_falls_through_without_interrupting_when_healthy(monkeypatch) -> None:
    _settings(monkeypatch)

    def _boom(*a, **k):  # pragma: no cover - must not be called
        raise AssertionError("a healthy estimate must not pause")

    monkeypatch.setattr(g, "interrupt", _boom)
    update = asyncio.run(g.human_review_gate(_healthy()))
    assert update["needs_human_review"] is False
    assert update["review_reasons"] == []


def test_the_gate_interrupts_first_and_then_applies_the_decision(monkeypatch) -> None:
    _settings(monkeypatch)
    payloads: list[dict] = []

    def _fake_interrupt(payload):
        payloads.append(payload)
        return {"decision": "approve", "note": "checked with client"}

    monkeypatch.setattr(g, "interrupt", _fake_interrupt)
    update = asyncio.run(g.human_review_gate(_healthy() | {"confidence": 0.2}))

    assert payloads[0]["gate"] == "low_confidence_review"
    assert payloads[0]["confidence"] == 0.2
    assert payloads[0]["threshold"] == 0.6
    assert update["needs_human_review"] is True
    assert update["status"] == "validated"
    assert update["human_decision"]["decision"] == "approve"
    # The human's decision is one auditable row on the trail.
    assert update["agent_contributions"][0]["agent"] == "human"
    assert update["agent_contributions"][0]["action"] == "review_decision"
