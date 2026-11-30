"""The graph's typed state and reducers (Session 13, Level 1)."""

from __future__ import annotations

import operator
import typing

from langgraph.channels import BinaryOperatorAggregate
from langgraph.graph import END, START, StateGraph

from app.domain.graph.state import EstimationState


def _channels():
    builder = StateGraph(EstimationState)
    builder.add_node("noop", lambda state: {})
    builder.add_edge(START, "noop")
    builder.add_edge("noop", END)
    return builder.compile().channels


def test_accumulator_fields_are_annotated_with_operator_add() -> None:
    hints = typing.get_type_hints(EstimationState, include_extras=True)
    for field in ("budget_matches", "errors", "events"):
        assert operator.add in getattr(hints[field], "__metadata__", ())
    assert getattr(hints["requirements"], "__metadata__", ()) == ()


def test_accumulator_fields_compile_to_reducer_channels() -> None:
    channels = _channels()
    for field in ("budget_matches", "errors", "events"):
        assert isinstance(channels[field], BinaryOperatorAggregate)
    assert not isinstance(channels["requirements"], BinaryOperatorAggregate)


def test_reducers_concatenate_partial_updates() -> None:
    channels = _channels()
    errors = channels["errors"].copy()
    errors.update([["first"]])
    errors.update([["second"]])
    assert errors.get() == ["first", "second"]

    matches = channels["budget_matches"].copy()
    matches.update([[{"component": "A", "reference_budget_id": "b1", "amount": 80.0, "distance": 0.1}]])
    matches.update([[{"component": "B", "reference_budget_id": "b2", "amount": 40.0, "distance": 0.2}]])
    assert [m["component"] for m in matches.get()] == ["A", "B"]
