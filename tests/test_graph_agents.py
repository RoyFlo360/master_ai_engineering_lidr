"""The Session-13 live agent package — the pure helpers first (Track L, Level 2).

``_common.py`` holds the module→task bookkeeping shared by the fan-out branch, the
recovery join and the estimate builder. It is pure on purpose: every rule below is
hand-computable, so the test states the arithmetic instead of trusting a mock.

Hours, not engineer-days: the whole repo estimates in hours, so there is no
conversion constant here — the reference's ``HOURS_PER_DAY`` does not port.
"""

from __future__ import annotations

from app.domain.graph.agents._common import (
    build_estimate,
    flag_reason,
    modules_from_structure,
    recompute_estimate_totals,
)


def _structure() -> dict:
    return {
        "modules": [
            {
                "name": "Auth",
                "description": "Accounts",
                "tasks": [
                    {"name": "Login", "description": "Password login"},
                    {"name": "Reset", "description": None},
                ],
            },
            {"name": "Search", "tasks": [{"name": "Index", "description": "Build index"}]},
        ],
        "confidence": "medium",
        "reasoning": "two modules",
    }


def _row(module: str, task: str, hours: int | None, reliability: float | None = 0.8) -> dict:
    return {
        "module": module,
        "task": task,
        "estimated_hours": hours,
        "reliability": reliability,
        "has_match": hours is not None,
    }


def test_modules_from_structure_drops_hours_and_keeps_the_tree() -> None:
    modules = modules_from_structure(_structure())
    assert [m["name"] for m in modules] == ["Auth", "Search"]
    assert [t["name"] for t in modules[0]["tasks"]] == ["Login", "Reset"]
    assert modules[0]["tasks"][1]["description"] is None


def test_modules_from_structure_tolerates_an_empty_or_missing_structure() -> None:
    assert modules_from_structure(None) == []
    assert modules_from_structure({}) == []
    assert modules_from_structure({"modules": []}) == []
    # A task with no name cannot be keyed, so it is dropped rather than guessed at.
    assert modules_from_structure({"modules": [{"name": "M", "tasks": [{"name": ""}]}]}) == [
        {"name": "M", "tasks": []}
    ]


def test_recompute_totals_counts_hours_and_grounding() -> None:
    modules = [
        {
            "name": "Auth",
            "tasks": [
                {"name": "Login", "estimated_hours": 8},
                {"name": "Reset", "estimated_hours": 4},
            ],
        },
        {"name": "Search", "tasks": [{"name": "Index", "estimated_hours": None}]},
    ]
    totals = recompute_estimate_totals(modules)
    assert totals["total_hours"] == 12
    assert totals["grounded_task_ratio"] == 0.667
    assert totals["confidence"] == "medium"


def test_recompute_totals_labels_a_fully_grounded_estimate_high() -> None:
    modules = [{"name": "A", "tasks": [{"name": "t", "estimated_hours": 5}]}]
    totals = recompute_estimate_totals(modules)
    assert totals["total_hours"] == 5
    assert totals["grounded_task_ratio"] == 1.0
    assert totals["confidence"] == "high"


def test_recompute_totals_labels_an_ungrounded_estimate_low() -> None:
    modules = [{"name": "A", "tasks": [{"name": "t", "estimated_hours": None}]}]
    totals = recompute_estimate_totals(modules)
    assert totals["total_hours"] == 0
    assert totals["grounded_task_ratio"] == 0.0
    assert totals["confidence"] == "low"


def test_recompute_totals_handles_no_tasks_without_dividing_by_zero() -> None:
    assert recompute_estimate_totals([]) == {
        "total_hours": 0,
        "grounded_task_ratio": 0.0,
        "confidence": "low",
    }


def test_build_estimate_grafts_hours_by_module_and_task() -> None:
    modules = modules_from_structure(_structure())
    hours = [_row("Auth", "Login", 8), _row("Auth", "Reset", 4), _row("Search", "Index", None)]
    estimate = build_estimate(modules, hours)

    login = estimate["modules"][0]["tasks"][0]
    assert login["name"] == "Login"
    assert login["estimated_hours"] == 8
    assert login["has_match"] is True

    index = estimate["modules"][1]["tasks"][0]
    assert index["estimated_hours"] is None
    assert index["has_match"] is False


def test_build_estimate_delegates_the_totals_to_one_helper() -> None:
    modules = modules_from_structure(_structure())
    hours = [_row("Auth", "Login", 8), _row("Auth", "Reset", 4)]
    estimate = build_estimate(modules, hours)
    assert estimate["total_hours"] == 12
    assert estimate["grounded_task_ratio"] == 0.667
    assert estimate["confidence"] == "medium"


def test_a_task_with_no_match_is_flagged_for_recovery() -> None:
    assert (
        flag_reason(_row("A", "t", None))
        == "no historical analog under the distance threshold"
    )


def test_a_contradictory_range_is_flagged_before_reliability() -> None:
    row = {**_row("A", "t", 10, reliability=0.9), "hours_range": {"low": 4, "high": 40}}
    assert flag_reason(row) == "historical analogs contradict (a range, not a point)"


def test_a_low_reliability_match_is_flagged() -> None:
    row = _row("A", "t", 10, reliability=0.2)
    assert flag_reason(row) == "low reliability (0.2)"


def test_a_close_and_agreed_match_is_not_flagged() -> None:
    assert flag_reason(_row("A", "t", 10, reliability=0.8)) is None
    # No range and no reliability still counts as fine: the hours are grounded.
    assert flag_reason({"module": "A", "task": "t", "estimated_hours": 3, "has_match": True}) is None
