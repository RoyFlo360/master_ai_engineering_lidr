"""Unit tests for the agent's trace and result schemas (Session 12)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.generation.agentic.agent_schemas import (
    AgentComponent,
    AgentEstimate,
    AgentRunResult,
    AgentStep,
    AgentTrace,
    SearchBudgetsArgs,
    SearchBudgetsFilters,
)


def test_search_args_require_a_non_empty_query() -> None:
    with pytest.raises(ValidationError):
        SearchBudgetsArgs(query="", filters=None)


def test_search_filters_are_all_optional() -> None:
    filters = SearchBudgetsFilters()

    assert filters.sectors is None
    assert filters.year_min is None


def test_trace_renders_a_placeholder_when_empty() -> None:
    assert "no tool steps" in AgentTrace().render()


def test_trace_renders_one_block_per_step_with_the_three_labels() -> None:
    trace = AgentTrace(
        steps=[
            AgentStep(step=1, reasoning_summary="decompose", tool="search_budgets",
                      tool_args={"query": "a"}, observation="1 item"),
            AgentStep(step=2, reasoning_summary="cost", tool="calculate_estimate",
                      tool_args={"components": []}, observation="total=115h"),
        ]
    )
    text = trace.render()

    assert "STEP 1" in text and "STEP 2" in text
    assert text.count("reasoning:") == 2
    assert text.count("action:") == 2
    assert text.count("observation:") == 2


def test_trace_strips_control_characters_from_the_arguments() -> None:
    trace = AgentTrace(
        steps=[AgentStep(step=1, tool="t", tool_args={"q": "a\x00b"}, observation="o")]
    )

    assert "\x00" not in trace.render()


def test_agent_component_rejects_negative_hours() -> None:
    with pytest.raises(ValidationError):
        AgentComponent(name="x", estimated_hours=-1, rationale="r")


def test_agent_estimate_confidence_is_a_closed_literal() -> None:
    with pytest.raises(ValidationError):
        AgentEstimate(components=[], total_hours=0, confidence="certain")


def test_agent_run_result_defaults_to_completed() -> None:
    result = AgentRunResult(trace=AgentTrace(), iterations=0)

    assert result.stopped_reason == "completed"
    assert result.estimate is None
    assert result.usage is None
    assert result.message is None


def test_out_of_scope_is_a_stop_reason_a_run_can_report() -> None:
    result = AgentRunResult(
        trace=AgentTrace(), iterations=1, stopped_reason="out_of_scope",
        message="not software",
    )

    assert result.stopped_reason == "out_of_scope"
    assert result.message == "not software"
