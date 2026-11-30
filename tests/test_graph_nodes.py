"""The five graph nodes, end to end on a MemorySaver (Session 13, Level 1).

Network-free: a scripted fake ``LLMWrapper`` (keyed on ``response_model``), a fake
retrieval backend, and the ``MemorySaver`` checkpointer. Asserts node order via the
call log, the ``budget_matches`` accumulator, and the conditional status.
"""

from __future__ import annotations

import asyncio

from langgraph.checkpoint.memory import MemorySaver

from app.config import Settings
from app.domain.graph.build import build_graph
from app.domain.graph.schemas import (
    ComponentClassification,
    ComponentEstimate,
    ComponentModel,
    ConsolidatedEstimate,
    RequirementsExtraction,
)

TRANSCRIPT = "A" * 200


class _FakeWrapper:
    def __init__(self, *, hours: int = 40) -> None:
        self._hours = hours
        self.calls: list[str] = []

    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        self.calls.append(response_model.__name__)
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(requirements=["billing backend", "invoice pdf"]), {}
        if response_model is ComponentClassification:
            return ComponentClassification(
                components=[ComponentModel(name="Billing", category="backend")]
            ), {}
        if response_model is ConsolidatedEstimate:
            return ConsolidatedEstimate(
                components=[
                    ComponentEstimate(name="Billing", estimated_hours=self._hours, rationale="median")
                ],
                total_hours=self._hours,
                confidence="high",
                reasoning="r",
            ), {}
        raise AssertionError(f"unexpected response_model {response_model!r}")


def _backend_factory(items):
    def _make(*args, **kwargs):
        async def _backend(query, sectors):
            return list(items)

        return _backend

    return _make


def _item(hours=40.0):
    return {
        "id": 1,
        "content_preview": "invoice",
        "sector": "finance",
        "budget_id": "B-1",
        "estimated_hours": hours,
        "distance": 0.1,
    }


def _run(monkeypatch, *, hours=40):
    monkeypatch.setattr(
        "app.config.get_settings", lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    )
    wrapper = _FakeWrapper(hours=hours)
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: wrapper)
    monkeypatch.setattr(
        "app.generation.rag.agent_retrieval.make_retrieval_backend",
        _backend_factory([_item()]),
    )
    graph = build_graph(MemorySaver())
    result = asyncio.run(
        graph.ainvoke(
            {"transcript": TRANSCRIPT, "estimation_id": "t1"},
            {"configurable": {"thread_id": "t1"}},
        )
    )
    return wrapper, result


def test_graph_runs_end_to_end_and_accumulates_matches(monkeypatch) -> None:
    wrapper, result = _run(monkeypatch)
    assert wrapper.calls == [
        "RequirementsExtraction",
        "ComponentClassification",
        "ConsolidatedEstimate",
    ]
    assert len(result["budget_matches"]) == 1
    assert result["budget_matches"][0]["amount"] == 40.0
    assert result["status"] == "validated"
    assert len(result["events"]) == 5


def test_an_out_of_range_estimate_routes_to_needs_review(monkeypatch) -> None:
    _wrapper, result = _run(monkeypatch, hours=400)
    assert result["status"] == "needs_review"
    assert result["errors"]  # the guardrail named the issue


def test_a_component_search_failure_is_soft(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.config.get_settings", lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    )
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: _FakeWrapper(hours=0))

    def _boom(*args, **kwargs):
        async def _backend(query, sectors):
            raise RuntimeError("retrieval down")

        return _backend

    monkeypatch.setattr(
        "app.generation.rag.agent_retrieval.make_retrieval_backend", _boom
    )
    graph = build_graph(MemorySaver())
    result = asyncio.run(
        graph.ainvoke(
            {"transcript": TRANSCRIPT, "estimation_id": "t2"},
            {"configurable": {"thread_id": "t2"}},
        )
    )
    # The node soft-fails into errors; the run still completes with needs_review.
    assert any("search_budgets failed" in e for e in result["errors"])
    assert result["status"] == "needs_review"
