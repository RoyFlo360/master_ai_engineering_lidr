"""The Session-13 live state: the keyed per-task hours reducer (Track L, Level 1).

``interrupt()`` RE-EXECUTES the interrupted node on resume, and the ``Send`` fan-out
can be re-entered. A plain ``operator.add`` accumulator would append a duplicate row
for every task on every pause. ``merge_task_hours`` keys on ``(module, task)`` so a
re-emitted row REPLACES the existing one instead of growing the list.

These tests are the contract for that: keyed, last-write-wins, order-preserving, and
inert when the list is untouched. The pre-work ``operator.add`` accumulators must
survive unchanged — the pre-work graph and its tests still depend on them.
"""

from __future__ import annotations

import operator
import typing

from langgraph.channels import BinaryOperatorAggregate
from langgraph.graph import END, START, StateGraph

from app.domain.graph.state import EstimationState, merge_task_hours


def _channels():
    builder = StateGraph(EstimationState)
    builder.add_node("noop", lambda state: {})
    builder.add_edge(START, "noop")
    builder.add_edge("noop", END)
    return builder.compile().channels


def _row(module: str, task: str, hours: int | None) -> dict:
    return {
        "module": module,
        "task": task,
        "estimated_hours": hours,
        "reliability": 0.8,
        "has_match": hours is not None,
    }


def test_merge_task_hours_keys_on_module_and_task() -> None:
    existing = [_row("Auth", "Login", 8)]
    new = [_row("Search", "Index", 12)]
    merged = merge_task_hours(existing, new)
    assert [(r["module"], r["task"]) for r in merged] == [
        ("Auth", "Login"),
        ("Search", "Index"),
    ]


def test_re_emitting_the_same_task_replaces_rather_than_appends() -> None:
    existing = [_row("Auth", "Login", 8)]
    new = [_row("Auth", "Login", 16)]
    merged = merge_task_hours(existing, new)
    assert len(merged) == 1
    assert merged[0]["estimated_hours"] == 16


def test_first_seen_order_is_preserved_across_an_update() -> None:
    existing = [_row("A", "one", 1), _row("B", "two", 2)]
    new = [_row("B", "two", 22), _row("C", "three", 3)]
    merged = merge_task_hours(existing, new)
    assert [(r["module"], r["task"]) for r in merged] == [
        ("A", "one"),
        ("B", "two"),
        ("C", "three"),
    ]
    assert merged[1]["estimated_hours"] == 22


def test_merge_task_hours_tolerates_missing_sides() -> None:
    assert merge_task_hours(None, None) == []
    assert merge_task_hours(None, [_row("A", "one", 1)]) == [_row("A", "one", 1)]
    assert merge_task_hours([_row("A", "one", 1)], None) == [_row("A", "one", 1)]


def test_task_hours_channel_uses_the_keyed_reducer() -> None:
    channels = _channels()
    channel = channels["task_hours"]
    assert isinstance(channel, BinaryOperatorAggregate)

    channel.update([[_row("Auth", "Login", 8)]])
    channel.update([[_row("Auth", "Login", 16)]])
    assert channel.get() == [_row("Auth", "Login", 16)]


def test_the_prework_accumulators_still_concatenate() -> None:
    hints = typing.get_type_hints(EstimationState, include_extras=True)
    for field in ("budget_matches", "errors", "events"):
        assert operator.add in getattr(hints[field], "__metadata__", ())

    channels = _channels()
    errors = channels["errors"].copy()
    errors.update([["first"]])
    errors.update([["second"]])
    assert errors.get() == ["first", "second"]


def test_task_hours_is_annotated_with_the_keyed_reducer_not_operator_add() -> None:
    hints = typing.get_type_hints(EstimationState, include_extras=True)
    metadata = getattr(hints["task_hours"], "__metadata__", ())
    assert merge_task_hours in metadata
    assert operator.add not in metadata


def test_the_live_channels_are_declared() -> None:
    hints = typing.get_type_hints(EstimationState, include_extras=True)
    for field in (
        "complexity",
        "reformulated_transcript",
        "structure",
        "approved_modules",
        "gate1_decision",
        "analysis_report",
        "gate2_decision",
        "proposal",
    ):
        assert field in hints, f"EstimationState is missing {field!r}"
