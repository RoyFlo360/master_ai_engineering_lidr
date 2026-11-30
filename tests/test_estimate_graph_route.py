"""The graph HTTP route (``POST /v1/estimate/graph``).

Integration: 200 shape, 503 when no graph is built, 422 on bounds, 502 on a node
failure — with ``app.state.graph`` swapped for a fake.
"""

from __future__ import annotations

import app.main as main

TRANSCRIPT = "x" * 120


class _GoodGraph:
    async def ainvoke(self, state, config):
        return {
            "estimation_id": state["estimation_id"],
            "requirements": ["billing backend"],
            "components": [{"name": "Billing", "category": "backend"}],
            "budget_matches": [{"component": "Billing", "reference_budget_id": "B", "amount": 40.0, "distance": 0.1}],
            "estimate": {"components": [], "total_hours": 40, "confidence": "high", "reasoning": "x"},
            "status": "validated",
            "errors": [],
            "events": [{"node": "extract_requirements", "label": "requirements", "message": "1"}],
        }


class _BoomGraph:
    async def ainvoke(self, state, config):
        raise RuntimeError("node blew up")


def test_graph_route_returns_the_run(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "graph", _GoodGraph())
    monkeypatch.setattr(main.app.state, "graph_checkpointer", "memory")
    response = client.post("/v1/estimate/graph", json={"transcript": TRANSCRIPT})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "validated"
    assert body["checkpointer"] == "memory"
    assert body["node_events"][0]["node"] == "extract_requirements"
    assert "flowchart" in body["graph_mermaid"]


def test_graph_route_503_when_no_graph(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "graph", None)
    response = client.post("/v1/estimate/graph", json={"transcript": TRANSCRIPT})
    assert response.status_code == 503


def test_graph_route_422_on_a_short_transcript(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "graph", _GoodGraph())
    response = client.post("/v1/estimate/graph", json={"transcript": "x" * 99})
    assert response.status_code == 422


def test_graph_route_502_on_a_node_failure(client, monkeypatch) -> None:
    monkeypatch.setattr(main.app.state, "graph", _BoomGraph())
    response = client.post("/v1/estimate/graph", json={"transcript": TRANSCRIPT})
    assert response.status_code == 502
    assert "blew up" not in response.text


def test_lifespan_builds_the_graph_with_the_labelled_fallback(client) -> None:
    # The hermetic settings use the SQLite default, so lifespan must fall back to a
    # MemorySaver and label it — a laptop run is never a silent non-resumable run.
    assert main.app.state.graph is not None
    assert main.app.state.graph_checkpointer == "memory"
