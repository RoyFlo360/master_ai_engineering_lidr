"""Decision tables for the agent's tools (Session 12).

A rule set rots at the edges. These parametrized tables cover every branch of
``validate_estimate`` and the ``search_budgets`` argument matrix, plus a row where
two validation issues coexist — the case a hand-written "one issue" test misses.
"""

from __future__ import annotations

import asyncio

import pytest

from app.generation.agentic.agent_schemas import SearchBudgetsArgs
from app.generation.agentic.agent_tools import calculate_estimate, search_budgets, validate_estimate


# --- validate_estimate truth table -----------------------------------------
# Each row: (hours, refs, total, expected_ok, expected_substring)
@pytest.mark.parametrize(
    ("hours", "refs", "total", "expected_ok", "substring"),
    [
        (100.0, [100.0], 100.0, True, None),                       # clean
        (50.0, [], 50.0, False, "no historical reference"),       # unbudgeted
        (1000.0, [100.0], 1000.0, False, "outside the plausible range"),
        (0.0, [100.0], 0.0, False, "non-positive"),               # non-positive total
        (100.0, [100.0], 999.0, False, "does not match"),         # total mismatch
        (15000.0, [15000.0], 20001.0, False, "implausibly large"),
    ],
)
def test_validate_estimate_truth_table(hours, refs, total, expected_ok, substring) -> None:
    result = validate_estimate(
        {"components": [{"name": "A", "estimated_hours": hours, "reference_amounts": refs}],
         "total_hours": total}
    )

    assert result["ok"] is expected_ok
    if substring is not None:
        assert any(substring in issue for issue in result["issues"])


def test_validate_reports_two_coexisting_issues() -> None:
    """An unbudgeted component AND a mismatched total must both be reported."""
    result = validate_estimate(
        {"components": [{"name": "A", "estimated_hours": 50.0, "reference_amounts": []}],
         "total_hours": 999.0}
    )
    joined = " ".join(result["issues"]).lower()

    assert "no historical reference" in joined
    assert "does not match" in joined


# --- search_budgets argument matrix ----------------------------------------


@pytest.mark.parametrize(
    ("raw", "should_raise"),
    [
        ({"query": "auth backend", "filters": None}, False),
        ({"query": "", "filters": None}, True),
        ({"query": "x", "filters": {"sectors": ["finance"]}}, False),
        ({"query": "x", "filters": {"year_min": 2025, "year_max": 2020}}, False),  # adapter decides
        ({"query": "x"}, False),  # filters is optional on the model (the tool schema sends it)
    ],
)
def test_search_budgets_argument_matrix(raw, should_raise) -> None:
    async def backend(args: SearchBudgetsArgs) -> list[dict]:
        return []

    if should_raise:
        with pytest.raises(Exception):
            asyncio.run(search_budgets(raw, backend=backend))
    else:
        result = asyncio.run(search_budgets(raw, backend=backend))
        assert result["count"] == 0


# --- calculate_estimate table ---------------------------------------------


@pytest.mark.parametrize(
    ("components", "expected_total"),
    [
        ([{"name": "A", "reference_amounts": [100.0]}], 115.0),
        ([{"name": "A", "reference_amounts": [100.0, 200.0]},
          {"name": "B", "reference_amounts": [300.0]}], 172.5 + 345.0),
        ([{"name": "A", "reference_amounts": []}], 0.0),
        ([], 0.0),
    ],
)
def test_calculate_estimate_table(components, expected_total) -> None:
    result = calculate_estimate({"components": components})

    assert result["total_hours"] == pytest.approx(expected_total, abs=0.1)
