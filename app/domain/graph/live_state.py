"""Turn a LangGraph ``StateSnapshot`` into the public live-run contract (Track L).

Pure on purpose: ``build_run_state`` and ``progress_state`` take any object with
``values`` / ``next`` / ``interrupts`` (a real ``StateSnapshot`` or a test fake), so
the pause/completed derivation is unit-testable without a graph or a database.

The one subtlety is the ``status``: while a run is paused it reads
``"awaiting_human_review"``, and that value is DERIVED here rather than written into
the state. The gate is genuinely mid-node while paused, and writing the status before
``interrupt()`` would break the interrupt-first discipline the gates rely on.
"""

from __future__ import annotations

from app.domain.schemas.graph_estimation import GraphRunState, PendingGate

AWAITING_REVIEW = "awaiting_human_review"


def _pending_gate(estimation_id: str, snapshot) -> PendingGate | None:
    """The gate a paused run waits on, or ``None``.

    Guarded on BOTH ``next`` and ``interrupts``: right after START the interrupt list
    can still be empty while ``next`` is populated — the run is mid-leg, not paused
    for a human.
    """
    if not getattr(snapshot, "next", None):
        return None
    interrupts = getattr(snapshot, "interrupts", None) or ()
    if not interrupts:
        return None
    value = getattr(interrupts[0], "value", None) or {}
    return PendingGate(
        gate=value.get("gate", "unknown"),
        estimation_id=estimation_id,
        payload={k: v for k, v in value.items() if k not in ("gate", "estimation_id")},
    )


def build_run_state(estimation_id: str, snapshot) -> GraphRunState:
    """The public run state for a snapshot, paused or completed."""
    values = getattr(snapshot, "values", None) or {}
    pending = _pending_gate(estimation_id, snapshot)
    paused = bool(getattr(snapshot, "next", None))

    status = AWAITING_REVIEW if pending is not None else (values.get("status") or "needs_review")
    return GraphRunState(
        estimation_id=estimation_id,
        state="paused" if paused else "completed",
        pending_gate=pending,
        complexity=values.get("complexity"),
        structure=values.get("structure"),
        approved_modules=values.get("approved_modules") or [],
        task_hours=values.get("task_hours") or [],
        estimate=values.get("estimate"),
        analysis_report=values.get("analysis_report"),
        proposal=values.get("proposal"),
        status=status,
        errors=values.get("errors") or [],
        events=values.get("events") or [],
    )


def progress_state(snapshot) -> str:
    """``running`` (mid-leg) | ``paused`` (at a gate) | ``completed`` (END)."""
    if not getattr(snapshot, "next", None):
        return "completed"
    return "paused" if (getattr(snapshot, "interrupts", None) or ()) else "running"
