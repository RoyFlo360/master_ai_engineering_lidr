"""Unit + decision-table tests for the agent's tools (Session 12)."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from app.generation.agentic.agent_schemas import SearchBudgetsArgs
from app.generation.agentic.agent_tools import (
    CONTINGENCY_FACTOR,
    TOOL_SCHEMAS,
    calculate_estimate,
    dispatch_tool,
    search_budgets,
    validate_estimate,
)


# --- calculate_estimate ----------------------------------------------------


def test_calculate_takes_the_median_plus_contingency() -> None:
    result = calculate_estimate(
        {"components": [{"name": "Auth", "reference_amounts": [100.0, 200.0, 300.0]}]}
    )

    assert result["components"][0]["estimated_hours"] == pytest.approx(
        200.0 * (1 + CONTINGENCY_FACTOR), abs=0.1
    )


def test_calculate_flags_an_unbudgeted_component_without_inventing_hours() -> None:
    result = calculate_estimate({"components": [{"name": "Mystery", "reference_amounts": []}]})

    component = result["components"][0]
    assert component["estimated_hours"] == 0.0
    assert component["unbudgeted"] is True


def test_calculate_sums_the_components() -> None:
    result = calculate_estimate(
        {
            "components": [
                {"name": "A", "reference_amounts": [100.0]},
                {"name": "B", "reference_amounts": [200.0]},
            ]
        }
    )

    assert result["total_hours"] == pytest.approx(115.0 + 230.0, abs=0.1)


def test_calculate_rejects_args_missing_reference_amounts() -> None:
    with pytest.raises(ValidationError):
        calculate_estimate({"components": [{"name": "A"}]})


# --- validate_estimate -----------------------------------------------------


def test_validate_passes_a_clean_estimate() -> None:
    result = validate_estimate(
        {"components": [{"name": "A", "estimated_hours": 115.0, "reference_amounts": [100.0]}],
         "total_hours": 115.0}
    )

    assert result["ok"] is True
    assert result["issues"] == []


def test_validate_flags_unbudgeted_and_total_mismatch_together() -> None:
    result = validate_estimate(
        {"components": [{"name": "A", "estimated_hours": 50.0, "reference_amounts": []}],
         "total_hours": 999.0}
    )
    joined = " ".join(result["issues"]).lower()

    assert result["ok"] is False
    assert "no historical reference" in joined
    assert "does not match" in joined


def test_validate_flags_nonpositive_total() -> None:
    result = validate_estimate({"components": [], "total_hours": 0.0})

    assert any("non-positive" in issue for issue in result["issues"])


# --- decision table: validate_estimate branches ----------------------------


@pytest.mark.parametrize(
    ("hours", "refs", "total", "expected_substring"),
    [
        (1000.0, [100.0], 1000.0, "outside the plausible range"),
        (100.0, [], 100.0, "no historical reference"),
        (50.0, [100.0], 50.0, None),                 # clean
        (600.0, [100.0], 600.0, "outside the plausible range"),
    ],
)
def test_validate_decision_table(hours, refs, total, expected_substring) -> None:
    result = validate_estimate(
        {"components": [{"name": "A", "estimated_hours": hours, "reference_amounts": refs}],
         "total_hours": total}
    )

    if expected_substring is None:
        assert result["ok"] is True
    else:
        assert any(expected_substring in issue for issue in result["issues"])


# --- search_budgets --------------------------------------------------------


def test_tool_schemas_are_the_three_documented_tools() -> None:
    names = [schema["name"] for schema in TOOL_SCHEMAS]

    assert names == ["search_budgets", "calculate_estimate", "validate_estimate"]


def test_search_budgets_uses_the_injected_backend() -> None:
    async def backend(args: SearchBudgetsArgs) -> list[dict]:
        assert args.query == "auth backend"
        return [{"id": 1, "estimated_hours": 420.0}]

    result = asyncio.run(
        search_budgets({"query": "auth backend", "filters": None}, backend=backend)
    )

    assert result["count"] == 1
    assert "420.0" in result["summary"]


def test_search_budgets_rejects_an_empty_query_before_calling_the_backend() -> None:
    called = False

    async def backend(args: SearchBudgetsArgs) -> list[dict]:
        nonlocal called
        called = True
        return []

    with pytest.raises(ValidationError):
        asyncio.run(search_budgets({"query": "", "filters": None}, backend=backend))

    assert called is False


# --- dispatch --------------------------------------------------------------


def test_dispatch_raises_on_an_unknown_tool() -> None:
    async def backend(args: SearchBudgetsArgs) -> list[dict]:
        return []

    with pytest.raises(ValueError, match="Unknown tool"):
        asyncio.run(dispatch_tool("nonexistent", {}, backend=backend))

def test_calculate_summary_reports_the_total_and_the_component_count() -> None:
    result = calculate_estimate(
        {"components": [{"name": "A", "reference_amounts": [100.0]},
                        {"name": "B", "reference_amounts": [200.0]}]}
    )

    assert "total=345.0h" in result["summary"]
    assert "2 components" in result["summary"]


def test_validate_summary_counts_the_issues() -> None:
    result = validate_estimate({"components": [], "total_hours": 0.0})

    assert "issue" in result["summary"]
    assert "passed" not in result["summary"]
