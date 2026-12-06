"""Snapshot → public run state (spec 030). Pure, so the pause derivation is testable.

The one subtlety is ``status``: while a run is paused it reads ``awaiting_human_review``,
and that value is DERIVED here rather than written into the graph state. The gate is
genuinely mid-node while paused, and writing the status before ``interrupt()`` would
break the interrupt-first discipline the gate relies on.
"""

from __future__ import annotations

from app.domain.graph.supervisor.state import privilege_violations
from app.domain.schemas.supervisor_estimation import (
    PendingHumanReview,
    SupervisorRunState,
)

AWAITING_REVIEW = "awaiting_human_review"


def _pending_review(estimation_id: str, snapshot) -> PendingHumanReview | None:
    """The review a paused run waits on, or ``None``.

    Guarded on BOTH ``next`` and ``interrupts``: right after START the interrupt list can
    still be empty while ``next`` is populated — the run is mid-leg, not paused for a
    human.
    """
    if not getattr(snapshot, "next", None):
        return None
    interrupts = getattr(snapshot, "interrupts", None) or ()
    if not interrupts:
        return None
    value = getattr(interrupts[0], "value", None) or {}
    return PendingHumanReview(
        gate=value.get("gate", "low_confidence_review"),
        estimation_id=estimation_id,
        reasons=value.get("reasons") or [],
        confidence=value.get("confidence"),
        threshold=value.get("threshold"),
        estimate=value.get("estimate"),
        validation=value.get("validation"),
    )


def build_run_state(estimation_id: str, snapshot) -> SupervisorRunState:
    """The public run state for a snapshot, paused or completed."""
    values = getattr(snapshot, "values", None) or {}
    paused = bool(getattr(snapshot, "next", None))
    pending = _pending_review(estimation_id, snapshot)

    status = (
        AWAITING_REVIEW if pending is not None else (values.get("status") or "needs_review")
    )
    return SupervisorRunState(
        estimation_id=estimation_id,
        state="paused" if paused else "completed",
        status=status,
        pending_review=pending,
        estimate=values.get("estimate"),
        confidence=values.get("confidence"),
        requirements=values.get("requirements") or [],
        components=values.get("components") or [],
        budget_matches=values.get("budget_matches") or [],
        validation=values.get("validation"),
        human_decision=values.get("human_decision"),
        routing_history=values.get("routing_history") or [],
        agent_contributions=values.get("agent_contributions") or [],
        privilege_violations=privilege_violations(values),
        errors=values.get("errors") or [],
    )
