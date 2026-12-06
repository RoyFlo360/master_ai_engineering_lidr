"""`SupervisorState` and its keyed accumulators (spec 030, Level 1).

The supervisor adds TWO accumulators to the live `EstimationState`, both KEYED rather
than `operator.add`, because `interrupt()` re-executes a node on resume: a plain concat
would grow phantom rows on every human pause.

* `agent_contributions` — the audit trail. Keyed on `(step, agent, action, args_digest)`
  because one agent legitimately calls one tool once per component within a single step;
  keying without the digest would make the second call REPLACE the first and the trail
  would silently lose rows. That is a regression test the reference calls out by name.
* `routing_history` — one supervisor decision per step.

`supervisor_steps` is deliberately a plain int with NO reducer: an accumulating counter
would break the step budget on resume.
"""

from __future__ import annotations

import operator
import typing

from langgraph.channels import BinaryOperatorAggregate
from langgraph.graph import END, START, StateGraph

from app.domain.graph.state import EstimationState
from app.domain.graph.supervisor.state import (
    SupervisorState,
    append_contributions,
    append_routing,
    privilege_violations,
)


def _channels():
    builder = StateGraph(SupervisorState)
    builder.add_node("noop", lambda state: {})
    builder.add_edge(START, "noop")
    builder.add_edge("noop", END)
    return builder.compile().channels


def _contribution(step: int, agent: str, action: str, digest: str | None, **extra):
    row = {
        "step": step,
        "agent": agent,
        "action": action,
        "tool": None,
        "outcome": "ok",
        "summary": "s",
        "args_digest": digest,
        "duration_ms": 1,
    }
    row.update(extra)
    return row


def test_supervisor_state_inherits_the_live_state() -> None:
    """Subclassing keeps the pre-work and live accumulators working unchanged."""
    hints = typing.get_type_hints(SupervisorState, include_extras=True)
    live = typing.get_type_hints(EstimationState, include_extras=True)
    for field in ("budget_matches", "errors", "events"):
        assert operator.add in getattr(hints[field], "__metadata__", ())
    assert "task_hours" in hints
    # Every live field is carried over — TypedDict inheritance, not a copy that drifts.
    assert set(live) <= set(hints)
    # And it is a real subclass of the live state (TypedDict flattens __bases__ to
    # (dict,); the declared base lives in __orig_bases__).
    assert EstimationState in getattr(SupervisorState, "__orig_bases__", ())


def test_the_new_accumulators_use_the_keyed_reducers_not_operator_add() -> None:
    hints = typing.get_type_hints(SupervisorState, include_extras=True)
    assert append_contributions in getattr(hints["agent_contributions"], "__metadata__", ())
    assert append_routing in getattr(hints["routing_history"], "__metadata__", ())
    assert operator.add not in getattr(hints["agent_contributions"], "__metadata__", ())


def test_the_step_counter_has_no_reducer() -> None:
    """An accumulating counter would break the step budget on resume."""
    hints = typing.get_type_hints(SupervisorState, include_extras=True)
    assert getattr(hints["supervisor_steps"], "__metadata__", ()) == ()


def test_the_keyed_channels_compile_to_reducer_channels() -> None:
    channels = _channels()
    assert isinstance(channels["agent_contributions"], BinaryOperatorAggregate)
    assert isinstance(channels["routing_history"], BinaryOperatorAggregate)


def test_contributions_accumulate_distinct_rows() -> None:
    rows = append_contributions(
        [_contribution(0, "budget_searcher", "tool:search_budgets", "aaa")],
        [_contribution(0, "budget_searcher", "tool:search_budgets", "bbb")],
    )
    assert len(rows) == 2


def test_repeated_tool_calls_in_one_step_are_kept_apart() -> None:
    """Same step, same agent, same action — different arguments — must be two rows.

    This is the bug post-mortem the reference names: keying on
    `(step, agent, action)` alone made the second search REPLACE the first and the
    audit trail lost a row per component.
    """
    first = _contribution(2, "budget_searcher", "tool:search_budgets", "d1")
    second = _contribution(2, "budget_searcher", "tool:search_budgets", "d2")
    rows = append_contributions([first], [second])
    assert [r["args_digest"] for r in rows] == ["d1", "d2"]


def test_re_emitting_the_same_contribution_is_idempotent() -> None:
    row = _contribution(1, "requirements_extractor", "extract_requirements", None)
    rows = append_contributions([row], [dict(row, summary="same key, new summary")])
    assert len(rows) == 1
    assert rows[0]["summary"] == "same key, new summary"


def test_routing_history_keys_on_step() -> None:
    a = {"step": 0, "next_agent": "requirements_extractor", "reason": "start", "source": "llm"}
    b = {"step": 0, "next_agent": "budget_searcher", "reason": "re-routed", "source": "fallback"}
    c = {"step": 1, "next_agent": "budget_searcher", "reason": "next", "source": "llm"}
    rows = append_routing(append_routing([a], [b]), [c])
    assert [r["step"] for r in rows] == [0, 1]
    assert rows[0]["next_agent"] == "budget_searcher"  # last write wins


def test_a_keyed_channel_is_idempotent_across_a_replay() -> None:
    channels = _channels()
    channel = channels["agent_contributions"]
    channel.update([[_contribution(0, "x", "y", "d1")]])
    channel.update([[_contribution(0, "x", "y", "d1")]])
    assert len(channel.get()) == 1


def test_privilege_violations_reads_the_denied_rows() -> None:
    state = {
        "agent_contributions": [
            _contribution(0, "requirements_extractor", "extract_requirements", None),
            _contribution(1, "requirements_extractor", "tool:search_budgets", "d", outcome="denied"),
        ]
    }
    assert [r["outcome"] for r in privilege_violations(state)] == ["denied"]


def test_privilege_violations_is_empty_without_a_trail() -> None:
    assert privilege_violations({}) == []
