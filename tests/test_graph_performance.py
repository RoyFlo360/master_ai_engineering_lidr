"""Bounded-workload invariants (Session 13).

Not benchmarks: call counts. The graph's cost is "one retrieval per component" and
"one node event per node"; the per-task hours pass is "one retrieval per task".
These pin the shape so a refactor cannot quietly multiply the billed calls.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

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
from app.generation.rag.task_hours import estimate_all

TRANSCRIPT = "A" * 200


class _CountingWrapper:
    def __init__(self) -> None:
        self.calls = 0

    def complete_structured(self, *, response_model, **kwargs):
        self.calls += 1
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(requirements=["a", "b"]), {}
        if response_model is ComponentClassification:
            return ComponentClassification(
                components=[
                    ComponentModel(name="Billing", category="backend"),
                    ComponentModel(name="Search", category="backend"),
                ]
            ), {}
        return ConsolidatedEstimate(
            components=[
                ComponentEstimate(name="Billing", estimated_hours=40, rationale="median"),
                ComponentEstimate(name="Search", estimated_hours=20, rationale="median"),
            ],
            total_hours=60,
            confidence="high",
            reasoning="r",
        ), {}


def _run(monkeypatch):
    monkeypatch.setattr(
        "app.config.get_settings", lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    )
    wrapper = _CountingWrapper()
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: wrapper)
    calls: list[str] = []

    def _factory(*args, **kwargs):
        async def _backend(query, sectors):
            calls.append(query)
            return [
                {
                    "id": len(calls),
                    "content_preview": query,
                    "sector": "finance",
                    "budget_id": "B",
                    "estimated_hours": 30.0,
                    "distance": 0.1,
                }
            ]

        return _backend

    monkeypatch.setattr(
        "app.generation.rag.agent_retrieval.make_retrieval_backend", _factory
    )
    graph = build_graph(MemorySaver())
    result = asyncio.run(
        graph.ainvoke(
            {"transcript": TRANSCRIPT, "estimation_id": "perf"},
            {"configurable": {"thread_id": "perf"}},
        )
    )
    return wrapper, calls, result


def test_the_graph_makes_exactly_three_llm_calls(monkeypatch) -> None:
    # extract + classify + generate, no matter how many components there are.
    wrapper, _calls, _result = _run(monkeypatch)
    assert wrapper.calls == 3


def test_search_runs_once_per_component(monkeypatch) -> None:
    _wrapper, calls, result = _run(monkeypatch)
    assert len(calls) == len(result["components"]) == 2


def test_one_event_per_node(monkeypatch) -> None:
    _wrapper, _calls, result = _run(monkeypatch)
    assert [e["node"] for e in result["events"]] == [
        "extract_requirements",
        "classify_components",
        "search_budgets",
        "generate_estimate",
        "validate_and_consolidate",
    ]


def test_task_hours_makes_one_retrieval_per_task(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.config.get_settings", lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    )
    seen: list[str] = []

    async def _retrieve(**kwargs):
        seen.append(kwargs["query"])
        chunk = SimpleNamespace(
            chunk_id=1, estimated_hours=40.0, distance=0.1, budget_id="B", sector="finance"
        )
        return SimpleNamespace(chunks=[chunk])

    modules = [
        SimpleNamespace(
            name="Billing",
            tasks=[
                SimpleNamespace(name="Invoice PDF", description=None),
                SimpleNamespace(name="Checkout", description=None),
                SimpleNamespace(name="Refunds", description=None),
            ],
        )
    ]
    asyncio.run(estimate_all(modules, retrieve_fn=_retrieve))
    assert len(seen) == 3
