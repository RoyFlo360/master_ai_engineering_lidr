"""Pure helpers shared by the live agent package (Session 13 live).

Kept free of I/O so they are trivially unit-testable and can be reused by the
fan-out branch, the recovery join and the estimate builder without duplicating the
module→task bookkeeping.

Everything here is in engineer-*hours*, which is this repo's only estimate unit. The
reference converts to engineer-days with a ``HOURS_PER_DAY`` constant; that constant
does not exist here, on purpose (see ``MISSING-session13`` deliberate difference 2).
"""

from __future__ import annotations

from typing import Any

#: A grounded task below this reliability is doubtful enough to hand to the recovery
#: agent. Falls back to the configured value so one knob governs both paths.
from app.config import get_settings


def _low_reliability() -> float:
    return get_settings().TASK_HOURS_LOW_RELIABILITY


def modules_from_structure(structure: dict | None) -> list[dict]:
    """``AgentStructure`` dump → ``TaskHoursModuleInput``-shaped list of dicts.

    ``[{"name": …, "tasks": [{"name": …, "description": …}]}]`` — the shape the human
    gate hands to the fan-out and the shape ``estimate_one`` consumes per task.

    A task with no name is dropped: it cannot be keyed in ``merge_task_hours``, and
    inventing a key would silently merge two different tasks.
    """
    modules: list[dict] = []
    for module in (structure or {}).get("modules") or []:
        modules.append(
            {
                "name": module.get("name"),
                "tasks": [
                    {"name": task.get("name"), "description": task.get("description")}
                    for task in (module.get("tasks") or [])
                    if task.get("name")
                ],
            }
        )
    return modules


def flag_reason(task_hours: dict) -> str | None:
    """Why (if at all) a per-task hours row is worth agentic recovery.

    Order matters: a task with no analogue has no range and no reliability to judge,
    so it is reported first. A contradictory range outranks a low reliability because
    the disagreement is the stronger signal.
    """
    if not task_hours.get("has_match"):
        return "no historical analog under the distance threshold"
    if task_hours.get("hours_range") is not None:
        return "historical analogs contradict (a range, not a point)"
    reliability = task_hours.get("reliability")
    if reliability is not None and reliability < _low_reliability():
        return f"low reliability ({reliability})"
    return None


def recompute_estimate_totals(modules: list[dict]) -> dict:
    """The headline totals derived from a module→task tree's ``estimated_hours``.

    A task is "grounded" when its ``estimated_hours`` is not ``None`` — so a human who
    fills a previously-unmatched task at the final gate grounds it. Shared by
    :func:`build_estimate` and the gate's override path, so the arithmetic lives in
    exactly one place.
    """
    total_hours = 0.0
    grounded = 0
    total_tasks = 0
    for module in modules or []:
        for task in module.get("tasks") or []:
            total_tasks += 1
            hours = task.get("estimated_hours")
            if hours is not None:
                total_hours += hours
                grounded += 1

    ratio = round(grounded / total_tasks, 3) if total_tasks else 0.0
    if total_tasks and grounded == total_tasks:
        confidence = "high"
    elif grounded == 0:
        confidence = "low"
    else:
        confidence = "medium"
    return {
        "total_hours": round(total_hours, 1) if isinstance(total_hours, float) else total_hours,
        "grounded_task_ratio": ratio,
        "confidence": confidence,
    }


def build_estimate(approved_modules: list[dict], task_hours: list[dict]) -> dict:
    """Assemble the structured estimate from the approved tree + per-task hours.

    Walks the human-approved module→task tree and grafts each task's grounded hours
    (matched by ``(module, task)``), then sums to totals. A task with no match keeps
    ``estimated_hours=None`` — flagged for the human at the final gate, never a zero.
    """
    by_key = {(row.get("module"), row.get("task")): row for row in task_hours or []}
    out_modules: list[dict] = []
    for module in approved_modules:
        tasks_out: list[dict] = []
        for task in module.get("tasks") or []:
            est = by_key.get((module.get("name"), task.get("name")))
            hours: Any = est.get("estimated_hours") if est else None
            tasks_out.append(
                {
                    "name": task.get("name"),
                    "description": task.get("description"),
                    "estimated_hours": hours,
                    "reliability": est.get("reliability") if est else None,
                    "has_match": bool(est and est.get("has_match")),
                }
            )
        out_modules.append({"name": module.get("name"), "tasks": tasks_out})

    return {"modules": out_modules, **recompute_estimate_totals(out_modules)}
