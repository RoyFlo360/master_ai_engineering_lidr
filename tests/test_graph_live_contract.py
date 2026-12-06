"""The live graph contract: snapshot → public state, the activity feed, the routes.

``build_run_state`` is PURE so the pause/complete derivation is unit-testable without a
graph. The routes are integration tests over a fake graph, mirroring
``tests/test_estimate_graph_route.py``'s pattern.

The live flow ships BESIDE the pre-work one: these tests also assert that
``POST /v1/estimate/graph`` still returns the OLD shape.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

import app.main as main

TRANSCRIPT = "x" * 120
LIVE = "/v1/estimate/graph/live"


# --------------------------------------------------------------------------- #
# Snapshot fakes                                                              #
# --------------------------------------------------------------------------- #
@dataclass
class _Interrupt:
    value: dict


@dataclass
class _Snapshot:
    values: dict = field(default_factory=dict)
    next: tuple = ()
    interrupts: tuple = ()
    created_at: str | None = "2026-12-06T00:00:00Z"


def _paused_snapshot() -> _Snapshot:
    return _Snapshot(
        values={
            "estimation_id": "e1",
            "complexity": "high",
            "structure": {"modules": []},
            "estimate": {"total_hours": 40, "confidence": "low"},
            "analysis_report": {"overall_confidence": "low"},
            "status": "needs_review",
            "errors": ["one soft failure"],
        },
        next=("human_gate_analysis",),
        interrupts=(
            _Interrupt(
                {
                    "gate": "final_review",
                    "estimation_id": "e1",
                    "estimate": {"total_hours": 40},
                    "analysis_report": {"overall_confidence": "low"},
                }
            ),
        ),
    )


def _completed_snapshot() -> _Snapshot:
    return _Snapshot(
        values={
            "estimation_id": "e1",
            "complexity": "medium",
            "task_hours": [{"module": "A", "task": "t", "estimated_hours": 8}],
            "estimate": {"total_hours": 8, "confidence": "high"},
            "status": "validated",
            "proposal": {"title": "Proposal"},
            "errors": [],
        }
    )


# --------------------------------------------------------------------------- #
# Pure derivation                                                             #
# --------------------------------------------------------------------------- #
def test_a_paused_run_surfaces_the_pending_gate_and_the_derived_status() -> None:
    from app.domain.graph.live_state import build_run_state

    run = build_run_state("e1", _paused_snapshot())

    assert run.state == "paused"
    assert run.pending_gate is not None
    assert run.pending_gate.gate == "final_review"
    assert run.pending_gate.estimation_id == "e1"
    # "awaiting_human_review" is DERIVED, never stored: the run is mid-node.
    assert run.status == "awaiting_human_review"
    # ``estimate`` is the run's persisted value, not the gate's echoed payload.
    assert run.estimate == {"total_hours": 40, "confidence": "low"}
    assert run.analysis_report == {"overall_confidence": "low"}
    assert run.errors == ["one soft failure"]


def test_a_completed_run_reads_its_status_from_the_state() -> None:
    from app.domain.graph.live_state import build_run_state

    run = build_run_state("e1", _completed_snapshot())

    assert run.state == "completed"
    assert run.pending_gate is None
    assert run.status == "validated"
    assert run.proposal == {"title": "Proposal"}
    assert run.task_hours[0]["estimated_hours"] == 8


def test_a_paused_run_with_no_interrupt_yet_has_no_pending_gate() -> None:
    """Right after START ``next`` can be populated while ``interrupts`` is still empty."""
    from app.domain.graph.live_state import build_run_state

    snapshot = _Snapshot(values={"estimation_id": "e1"}, next=("classifier_agent",))
    run = build_run_state("e1", snapshot)

    assert run.state == "paused"
    assert run.pending_gate is None
    assert run.status == "needs_review"


def test_progress_state_distinguishes_running_from_paused() -> None:
    from app.domain.graph.live_state import progress_state

    assert progress_state(_Snapshot(next=())) == "completed"
    assert progress_state(_Snapshot(next=("x",))) == "running"
    assert progress_state(_paused_snapshot()) == "paused"


# --------------------------------------------------------------------------- #
# The activity feed                                                           #
# --------------------------------------------------------------------------- #
def test_describe_node_reads_each_agents_update() -> None:
    from app.domain.graph.activity import describe_node

    lines = describe_node("classifier_agent", {"complexity": "high"})
    assert lines[0]["node"] == "classifier"
    assert "high" in lines[0]["message"]

    lines = describe_node(
        "human_gate_structure", {"approved_modules": [{"name": "A", "tasks": [{"name": "t"}]}]}
    )
    assert lines[0]["node"] == "gate_structure"

    lines = describe_node(
        "estimate_task_hours",
        {"task_hours": [{"module": "A", "task": "t", "estimated_hours": 8, "has_match": True}]},
    )
    assert "8h" in lines[0]["message"]


def test_describe_node_never_raises_on_an_unknown_or_empty_shape() -> None:
    from app.domain.graph.activity import describe_node

    assert describe_node("not_a_node", {}) == []
    assert describe_node("classifier_agent", {}) != []


def test_the_in_process_activity_log_appends_reads_and_resets() -> None:
    from app.domain.graph.activity import GraphActivityLog

    log = GraphActivityLog(redis=None)
    log.append("e1", node="classifier", label="Classifier", message="high")
    log.append("e1", node="structure", label="Structure", message="2 modules")
    entries = log.read("e1")
    assert [e["node"] for e in entries] == ["classifier", "structure"]
    assert [e["seq"] for e in entries] == [0, 1]

    log.reset("e1")
    assert log.read("e1") == []
    # Runs are isolated by id.
    assert log.read("other") == []


# --------------------------------------------------------------------------- #
# Routes                                                                      #
# --------------------------------------------------------------------------- #
class _LiveGraph:
    def __init__(self, snapshot=None) -> None:
        self.snapshot = snapshot or _completed_snapshot()
        self.invoked: list = []

    async def ainvoke(self, payload, config):
        self.invoked.append(payload)
        return self.snapshot.values

    async def aget_state(self, config):
        return self.snapshot


class _MissingGraph:
    async def aget_state(self, config):
        return _Snapshot(values={}, next=(), interrupts=(), created_at=None)


def test_start_returns_the_run_state(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "live_graph", _LiveGraph())
    response = client.post(LIVE, json={"transcript": TRANSCRIPT})
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "completed"
    assert body["status"] == "validated"
    assert body["estimation_id"]


def test_start_503_when_the_live_graph_is_absent(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "live_graph", None)
    assert client.post(LIVE, json={"transcript": TRANSCRIPT}).status_code == 503


def test_start_422_on_a_short_transcript(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "live_graph", _LiveGraph())
    assert client.post(LIVE, json={"transcript": "too short"}).status_code == 422


def test_resume_409_when_nothing_is_pending(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "live_graph", _LiveGraph(_completed_snapshot()))
    response = client.post(f"{LIVE}/e1/resume", json={"decision": {"validated": True}})
    assert response.status_code == 409


def test_resume_continues_a_paused_run(client, monkeypatch) -> None:
    graph = _LiveGraph(_paused_snapshot())
    monkeypatch.setattr(main.app.state, "live_graph", graph)
    response = client.post(f"{LIVE}/e1/resume", json={"decision": {"validated": True}})
    assert response.status_code == 200
    assert response.json()["state"] == "paused"


def test_state_404_for_an_unknown_estimation_id(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "live_graph", _MissingGraph())
    assert client.get(f"{LIVE}/nope/state").status_code == 404


def test_state_returns_a_paused_snapshot(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "live_graph", _LiveGraph(_paused_snapshot()))
    response = client.get(f"{LIVE}/e1/state")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "awaiting_human_review"
    assert body["pending_gate"]["gate"] == "final_review"


def test_the_prework_graph_route_is_untouched(client, monkeypatch) -> None:
    """The live router must not shadow or change ``POST /v1/estimate/graph``."""
    class _OldGraph:
        async def ainvoke(self, state, config):
            return {
                "estimation_id": state["estimation_id"],
                "status": "validated",
                "estimate": {"total_hours": 1},
                "errors": [],
                "events": [],
            }

    monkeypatch.setattr(main.app.state, "graph", _OldGraph())
    monkeypatch.setattr(main.app.state, "graph_checkpointer", "memory")
    body = client.post("/v1/estimate/graph", json={"transcript": TRANSCRIPT}).json()
    # The OLD contract: checkpointer + node_events, not state/pending_gate.
    assert "checkpointer" in body
    assert "node_events" in body
    assert "pending_gate" not in body


def test_the_run_state_carries_the_node_event_trace() -> None:
    """The graph records `events`; dropping them made the run unauditable over HTTP."""
    from app.domain.graph.live_state import build_run_state

    snapshot = _completed_snapshot()
    snapshot.values["events"] = [
        {"node": "classifier_agent", "label": "complexity", "message": "high"},
        {"node": "analysis_agent", "label": "analysis", "message": "medium confidence"},
    ]
    run = build_run_state("e1", snapshot)

    assert [e["node"] for e in run.events] == ["classifier_agent", "analysis_agent"]
    assert run.events[0]["message"] == "high"


def test_the_run_state_defaults_to_no_events() -> None:
    from app.domain.graph.live_state import build_run_state

    run = build_run_state("e1", _completed_snapshot())
    assert run.events == []