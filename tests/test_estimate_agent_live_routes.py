"""The two-phase agent HTTP routes (``/agent/structure``, ``/agent/hours``).

Integration: status mapping — 503 without an OpenAI client, 422 on a model outside
the allow-list, 200 with the conductor faked.
"""

from __future__ import annotations

from app.generation.rag.schemas import GenerateResult, StructureEstimate, TaskHoursResult


def _allow_client(monkeypatch):
    monkeypatch.setattr(
        "app.generation.agentic.router.get_async_openai_client", lambda: object()
    )


def _query_body() -> dict:
    return {"query": {"summary": "A platform", "search_query": "platform"}}


def test_structure_route_503_without_a_client(client, monkeypatch) -> None:
    monkeypatch.setattr(
        "app.generation.agentic.router.get_async_openai_client", lambda: None
    )
    response = client.post("/v1/estimate/agent/structure", json=_query_body())
    assert response.status_code == 503


def test_structure_route_422_on_a_model_outside_the_allow_list(client, monkeypatch) -> None:
    _allow_client(monkeypatch)
    response = client.post(
        "/v1/estimate/agent/structure", json={**_query_body(), "model": "gpt-3.5-turbo"}
    )
    assert response.status_code == 422


def test_structure_route_returns_the_proposed_structure(client, monkeypatch) -> None:
    _allow_client(monkeypatch)

    async def _propose(query, **kwargs):
        return GenerateResult(estimate=StructureEstimate(summary="Proposed"))

    monkeypatch.setattr(
        "app.domain.agent_estimation.agent_propose_structure", _propose
    )
    response = client.post("/v1/estimate/agent/structure", json=_query_body())
    assert response.status_code == 200
    assert response.json()["estimate"]["summary"] == "Proposed"


def test_hours_route_returns_the_hours_result(client, monkeypatch) -> None:
    _allow_client(monkeypatch)

    async def _hours(modules, **kwargs):
        return TaskHoursResult(tasks=[])

    monkeypatch.setattr(
        "app.domain.agent_estimation.agent_estimate_task_hours", _hours
    )
    response = client.post(
        "/v1/estimate/agent/hours",
        json={"modules": [{"name": "Billing", "tasks": [{"name": "Invoice PDF"}]}]},
    )
    assert response.status_code == 200
    assert response.json()["tasks"] == []


def test_hours_route_rejects_empty_modules(client, monkeypatch) -> None:
    _allow_client(monkeypatch)
    response = client.post("/v1/estimate/agent/hours", json={"modules": []})
    assert response.status_code == 422
