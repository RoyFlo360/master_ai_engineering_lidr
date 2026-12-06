"""The supervisor HTTP contract: start / resume / state (spec 030, Level 2).

Three verbs over one `thread_id`, the same posture as the Session-13 live router. The
contract toward the caller is unchanged — transcript in, estimate plus `status` out —
with ONE new fact the client must understand: a run can pause (`awaiting_human_review`)
and is continued by a resume verb.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

import app.main as main

TRANSCRIPT = "x" * 120
BASE = "/v1/estimate/supervisor"


@dataclass
class _Interrupt:
    value: dict


@dataclass
class _Snapshot:
    values: dict = field(default_factory=dict)
    next: tuple = ()
    interrupts: tuple = ()
    created_at: str | None = "2026-12-06T00:00:00Z"


def _paused() -> _Snapshot:
    return _Snapshot(
        values={
            "estimation_id": "e1",
            "confidence": 0.35,
            "status": "needs_review",
            "estimate": {"modules": [], "total_hours": 40},
            "validation": {"ok": False, "issues": ["range"]},
            "routing_history": [{"step": 0, "next_agent": "requirements_extractor",
                                 "reason": "r", "source": "llm"}],
            "agent_contributions": [{"step": 0, "agent": "requirements_extractor",
                                     "action": "extract_requirements", "tool": None,
                                     "outcome": "ok", "summary": "2", "args_digest": None,
                                     "duration_ms": 1}],
            "errors": [],
        },
        next=("human_review_gate",),
        interrupts=(_Interrupt({"gate": "low_confidence_review", "estimation_id": "e1",
                                "reasons": ["confidence 0.35 is below the 0.60 threshold"],
                                "confidence": 0.35, "threshold": 0.6,
                                "estimate": {"total_hours": 40},
                                "validation": {"ok": False}}),),
    )


def _completed() -> _Snapshot:
    return _Snapshot(
        values={
            "estimation_id": "e1",
            "confidence": 0.9,
            "status": "validated",
            "estimate": {"modules": [], "total_hours": 40},
            "requirements": ["a"],
            "components": [{"name": "A", "category": "b"}],
            "budget_matches": [],
            "routing_history": [],
            "agent_contributions": [],
            "errors": [],
        }
    )


# --------------------------------------------------------------------------- #
# The pure derivation                                                         #
# --------------------------------------------------------------------------- #
def test_a_paused_run_reports_awaiting_human_review() -> None:
    from app.domain.graph.supervisor.contract import build_run_state

    run = build_run_state("e1", _paused())
    assert run.state == "paused"
    assert run.status == "awaiting_human_review"
    assert run.pending_review is not None
    assert run.pending_review.gate == "low_confidence_review"
    assert run.pending_review.reasons
    assert run.pending_review.threshold == 0.6


def test_a_completed_run_reads_its_status_from_the_state() -> None:
    from app.domain.graph.supervisor.contract import build_run_state

    run = build_run_state("e1", _completed())
    assert run.state == "completed"
    assert run.status == "validated"
    assert run.pending_review is None


def test_denied_actions_surface_as_privilege_violations() -> None:
    from app.domain.graph.supervisor.contract import build_run_state

    snapshot = _completed()
    snapshot.values["agent_contributions"] = [
        {"step": 1, "agent": "requirements_extractor", "action": "tool:search_budgets",
         "tool": "search_budgets", "outcome": "denied", "summary": "no", "args_digest": "d",
         "duration_ms": 1}
    ]
    run = build_run_state("e1", snapshot)
    assert [v["outcome"] for v in run.privilege_violations] == ["denied"]


def test_a_paused_run_whose_interrupt_list_is_empty_has_no_pending_review() -> None:
    from app.domain.graph.supervisor.contract import build_run_state

    run = build_run_state("e1", _Snapshot(values={"estimation_id": "e1"}, next=("supervisor",)))
    assert run.pending_review is None
    assert run.status == "needs_review"


# --------------------------------------------------------------------------- #
# The routes                                                                  #
# --------------------------------------------------------------------------- #
class _Graph:
    def __init__(self, snapshot=None) -> None:
        self.snapshot = snapshot or _completed()
        self.invoked: list = []

    async def ainvoke(self, payload, config):
        self.invoked.append(payload)
        return self.snapshot.values

    async def aget_state(self, config):
        return self.snapshot


class _Unknown:
    async def aget_state(self, config):
        return _Snapshot(values={}, next=(), interrupts=(), created_at=None)


def test_start_returns_the_run_state(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", _Graph(), raising=False)
    response = client.post(BASE, json={"transcript": TRANSCRIPT})
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "completed"
    assert body["status"] == "validated"
    assert body["estimation_id"]


def test_start_503_when_the_graph_is_absent(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", None, raising=False)
    assert client.post(BASE, json={"transcript": TRANSCRIPT}).status_code == 503


def test_start_422_on_a_short_transcript(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", _Graph(), raising=False)
    assert client.post(BASE, json={"transcript": "short"}).status_code == 422


def test_start_502_on_a_node_failure(client, monkeypatch) -> None:
    class _Boom:
        async def ainvoke(self, payload, config):
            raise RuntimeError("node blew up")

        async def aget_state(self, config):  # pragma: no cover
            return _completed()

    monkeypatch.setattr(main.app.state, "supervisor_graph", _Boom(), raising=False)
    response = client.post(BASE, json={"transcript": TRANSCRIPT})
    assert response.status_code == 502
    assert "blew up" not in response.json()["detail"]


def test_resume_409_when_nothing_is_pending(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", _Graph(_completed()), raising=False)
    response = client.post(f"{BASE}/e1/resume", json={"decision": "approve"})
    assert response.status_code == 409


def test_resume_422_on_an_unknown_decision(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", _Graph(_paused()), raising=False)
    response = client.post(f"{BASE}/e1/resume", json={"decision": "maybe"})
    assert response.status_code == 422


def test_resume_continues_a_paused_run(client, monkeypatch) -> None:
    graph = _Graph(_paused())
    monkeypatch.setattr(main.app.state, "supervisor_graph", graph, raising=False)
    response = client.post(f"{BASE}/e1/resume", json={"decision": "approve"})
    assert response.status_code == 200
    assert response.json()["state"] == "paused"


def test_state_404_for_an_unknown_id(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", _Unknown(), raising=False)
    assert client.get(f"{BASE}/nope/state").status_code == 404


def test_state_returns_the_paused_snapshot(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "supervisor_graph", _Graph(_paused()), raising=False)
    body = client.get(f"{BASE}/e1/state").json()
    assert body["status"] == "awaiting_human_review"
    assert body["pending_review"]["gate"] == "low_confidence_review"


def test_resume_502_on_a_provider_failure(client, monkeypatch) -> None:
    class _Boom:
        async def ainvoke(self, payload, config):
            raise RuntimeError("provider down")

        async def aget_state(self, config):
            return _paused()

    monkeypatch.setattr(main.app.state, "supervisor_graph", _Boom(), raising=False)
    assert client.post(f"{BASE}/e1/resume", json={"decision": "approve"}).status_code == 502
