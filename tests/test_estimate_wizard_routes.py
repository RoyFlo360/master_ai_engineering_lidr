"""The deterministic wizard routes (``/stages/structure``, ``/tasks/hours``).

Integration: HTTP status + body, with the LLM wrapper and retrieval faked — no
provider, no database.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.config import Settings
from app.generation.rag.schemas import StructureEstimate


def _hermetic(monkeypatch):
    monkeypatch.setattr(
        "app.config.get_settings",
        lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k"),
    )


class _FakeWrapper:
    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        return response_model(summary="Structured", modules=[], confidence="medium", reasoning="r"), {}


def test_structure_route_returns_a_generate_result(client, monkeypatch) -> None:
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: _FakeWrapper())
    response = client.post(
        "/v1/estimate/stages/structure",
        json={"query": {"summary": "A platform", "search_query": "platform"}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["estimate"]["summary"] == "Structured"


def test_structure_route_maps_a_provider_failure_to_502(client, monkeypatch) -> None:
    class _Boom:
        def complete_structured(self, **kwargs):
            raise RuntimeError("provider down")

    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: _Boom())
    response = client.post(
        "/v1/estimate/stages/structure",
        json={"query": {"summary": "A platform", "search_query": "platform"}},
    )
    assert response.status_code == 502
    assert "provider down" not in response.text


def test_structure_route_rejects_an_unknown_field(client) -> None:
    response = client.post(
        "/v1/estimate/stages/structure",
        json={"query": {"summary": "A platform", "search_query": "p"}, "nope": 1},
    )
    assert response.status_code == 422


def test_tasks_hours_route_grounds_on_fake_retrieval(client, monkeypatch) -> None:
    _hermetic(monkeypatch)

    async def _fake_retrieve(**kwargs):
        chunk = SimpleNamespace(
            chunk_id=1, estimated_hours=40.0, distance=0.1, budget_id="B-1", sector="finance"
        )
        return SimpleNamespace(chunks=[chunk])

    monkeypatch.setattr("app.generation.rag.retrieval.pipeline.retrieve", _fake_retrieve)
    response = client.post(
        "/v1/estimate/tasks/hours",
        json={"modules": [{"name": "Billing", "tasks": [{"name": "Invoice PDF"}]}]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["tasks"][0]["has_match"] is True
    assert body["tasks"][0]["estimated_hours"] == 40


def test_tasks_hours_route_rejects_empty_modules(client) -> None:
    response = client.post("/v1/estimate/tasks/hours", json={"modules": []})
    assert response.status_code == 422
