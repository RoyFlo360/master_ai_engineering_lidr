"""Failure mode #1 — the supervisor ping-pongs because only the step budget stops it.

SYMPTOM (live): the router keeps choosing an agent that has already done its work,
because "already acted" is decided from whether the agent produced OUTPUT rather than
whether it was DISPATCHED. A legitimately-empty budget search (no precedent) produces
no output, so the router sends it back forever and only ``SUPERVISOR_MAX_STEPS`` ends
the run — with a ``limit`` row, not a decision.

CAUSE: the legality check never consults ``routing_history``. An agent that ran and
found nothing looks identical to an agent that never ran.

FIX (str_replace on screen): make the guard consult the dispatch history —
``... and not _already_ran(target, history)`` — so "the search completed and was empty"
is a fact the router can read. The real router in ``supervisor.py`` keys on dispatch for
exactly this reason.

Both routers below see the same state; only the guard differs.
"""

from __future__ import annotations

ORDER = ["requirements_extractor", "budget_searcher", "estimate_generator", "finish"]
MAX_STEPS = 6


def _already_ran(agent: str, history: list[dict]) -> bool:
    return any(row.get("next_agent") == agent for row in history)


def broken_next(state: dict) -> str:
    """BROKEN: "done" is inferred from OUTPUT, so an empty search never looks done."""
    if not state.get("requirements"):
        return "requirements_extractor"
    if not state.get("budget_matches"):
        return "budget_searcher"  # empty search -> still empty -> loops
    if not state.get("estimate"):
        return "estimate_generator"
    return "finish"


def fixed_next(state: dict) -> str:
    """FIXED: "done" is inferred from DISPATCH, so an empty search counts as complete."""
    history = state.get("routing_history") or []
    for candidate in ORDER:
        if candidate == "finish":
            return "finish"
        if not _already_ran(candidate, history):
            return candidate
    return "finish"


def run(router, state: dict) -> tuple[int, str]:
    """Drive ``router`` from the same starting state and report (steps, stop reason)."""
    history: list[dict] = []
    for step in range(1, MAX_STEPS + 1):
        target = router({**state, "routing_history": history})
        history.append({"step": step, "next_agent": target})
        if target == "finish":
            return step, "decision"
    return MAX_STEPS, "limit"


if __name__ == "__main__":  # pragma: no cover - teaching demo
    no_precedent = {"requirements": [], "budget_matches": [], "estimate": None}
    print("broken:", run(broken_next, no_precedent))
    print("fixed: ", run(fixed_next, no_precedent))
