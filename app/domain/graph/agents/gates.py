"""The two human gates (HITL) — ``interrupt()`` / ``Command(resume=…)`` (Track L).

A gate node PAUSES the graph and surfaces a payload for a human to review. The run
stays paused — its state durably held by the checkpointer — until the caller resumes
it with ``Command(resume=<decision>)``, at which point ``interrupt`` RETURNS that
decision and the node finishes.

**Discipline (the "state does not survive the pause" pitfall).** A gate calls
``interrupt()`` FIRST and only writes plain, last-write-wins fields afterwards. It
never writes an accumulator (reducer) channel before interrupting: on resume,
LangGraph RE-EXECUTES the whole node from the top, so any write above the
``interrupt()`` would run twice and, for a reducer, double-append.
"""

from __future__ import annotations

import structlog
from langgraph.types import interrupt

from app.domain.graph.agents._common import modules_from_structure, recompute_estimate_totals

log = structlog.get_logger()


async def human_gate_structure(state: dict) -> dict:
    """HUMAN GATE 1 — review/edit the module→task breakdown, then approve.

    Resume decision shape::

        {"approved": bool, "modules": [{"name": …, "tasks": [{"name", "description"}]}]}

    Omit ``modules`` to accept the structure as proposed.
    """
    decision = interrupt(
        {
            "gate": "structure_review",
            "estimation_id": state.get("estimation_id"),
            "complexity": state.get("complexity"),
            "structure": state.get("structure"),
        }
    )
    decision = decision or {}
    modules = decision.get("modules") or modules_from_structure(state.get("structure"))
    log.info(
        "graph_gate_structure_resumed",
        approved=decision.get("approved"),
        modules=len(modules),
    )
    return {
        "approved_modules": modules,
        "gate1_decision": decision,
        "events": [
            {
                "node": "human_gate_structure",
                "label": "gate1",
                "message": f"{len(modules)} modules approved",
            }
        ],
    }


async def human_gate_analysis(state: dict) -> dict:
    """HUMAN GATE 2 — final review: validate, complete missing data, decide.

    Resume decision shape::

        {"validated": bool, "estimate_overrides": {...}, "want_proposal": bool}

    ``estimate_overrides`` are merged over the estimate; the headline totals are then
    re-derived so a human who filled an ungrounded task does not leave a total that
    contradicts the components.
    """
    decision = interrupt(
        {
            "gate": "final_review",
            "estimation_id": state.get("estimation_id"),
            "estimate": state.get("estimate"),
            "analysis_report": state.get("analysis_report"),
        }
    )
    decision = decision or {}
    overrides = decision.get("estimate_overrides") or {}
    estimate = {**(state.get("estimate") or {}), **overrides}
    if estimate.get("modules"):
        estimate = {**estimate, **recompute_estimate_totals(estimate["modules"])}
    status = "validated" if decision.get("validated") else "needs_review"
    log.info(
        "graph_gate_analysis_resumed",
        validated=decision.get("validated"),
        want_proposal=decision.get("want_proposal"),
        overrides=len(overrides),
        status=status,
    )
    return {
        "estimate": estimate,
        "gate2_decision": decision,
        "status": status,
        "events": [
            {
                "node": "human_gate_analysis",
                "label": "gate2",
                "message": f"{status} (want_proposal={decision.get('want_proposal')})",
            }
        ],
    }
