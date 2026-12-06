"""The live flow end to end over a ``MemorySaver``: pause, resume, complete (L3+L5).

This is the test the plan flagged as risk #7 — ``interrupt()`` is new to this repo, and
the checkpoint payload has to survive Pydantic → dict → JSON. It drives the REAL
compiled graph with the real gates and the real reducers; only the four external
dependencies are faked (the LLM wrapper, the structure agent, ``estimate_one`` and the
recovery agent), so nothing reaches a provider.

It also pins the two bug post-mortems the reference calls out:
``test_repeated_tool_calls_in_one_step_are_kept_apart`` has no analogue here (the
supervisor owns it), but the fan-out's own duplicate hazard does: a resume must not
append a second ``task_hours`` row.
"""

from __future__ import annotations

import asyncio

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.config import Settings
from app.domain.graph.agents import hours as hours_module
from app.domain.graph.agents import structure as structure_module
from app.domain.graph.build_live import build_live_graph
from app.domain.graph.schemas import ComplexityClassification, ReliabilityReport, WeakPoint
from app.generation.agentic.agent_schemas import (
    AgentStructure,
    AgentTaskNode,
    AgentModuleNode,
)
from app.domain.schemas.agent_trace import AgentTrace
from app.generation.rag.schemas import TaskHoursEstimate

TRANSCRIPT = "y" * 200


class _Wrapper:
    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        if response_model is ComplexityClassification:
            return (
                ComplexityClassification(
                    complexity="medium",
                    reformulated_transcript="A billing service with invoice PDFs.",
                    reasoning="two components",
                ),
                {},
            )
        if response_model is ReliabilityReport:
            return (
                ReliabilityReport(
                    overall_confidence="high",
                    grounded_task_ratio=1.0,
                    weak_points=[],
                    summary="fully grounded",
                ),
                {},
            )
        raise AssertionError(f"unexpected response_model {response_model!r}")


async def _fake_structure(brief, *, client, model, reasoning_effort="medium", persona=None):
    return (
        AgentStructure(
            modules=[
                AgentModuleNode(
                    name="Billing",
                    tasks=[
                        AgentTaskNode(name="Invoice PDF", description="render"),
                        AgentTaskNode(name="Invoice list", description="list"),
                    ],
                )
            ],
            confidence="high",
            reasoning="one module",
        ),
        AgentTrace(),
    )


async def _fake_estimate_one(module, name, description, **kwargs):
    return TaskHoursEstimate(
        module=module,
        task=name,
        description=description,
        estimated_hours=10,
        reliability=0.9,
        has_match=True,
    )


def _patch(monkeypatch):
    monkeypatch.setattr(
        "app.config.get_settings",
        lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k"),
    )
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: _Wrapper())
    monkeypatch.setattr(structure_module, "run_structure_agent", _fake_structure)
    monkeypatch.setattr(structure_module, "get_async_openai_client", lambda: object())
    monkeypatch.setattr(hours_module, "estimate_one", _fake_estimate_one)


def _run_cycle(monkeypatch):
    _patch(monkeypatch)
    graph = build_live_graph(MemorySaver())
    config = {"configurable": {"thread_id": "s13l:e1"}}

    async def _flow():
        await graph.ainvoke({"transcript": TRANSCRIPT, "estimation_id": "e1"}, config)
        first = await graph.aget_state(config)

        await graph.ainvoke(Command(resume={"approved": True}), config)
        second = await graph.aget_state(config)

        await graph.ainvoke(Command(resume={"validated": True, "want_proposal": False}), config)
        final = await graph.aget_state(config)
        return first, second, final

    return asyncio.run(_flow())


def test_the_flow_pauses_at_gate_one_before_any_task_hours(monkeypatch) -> None:
    first, _second, _final = _run_cycle(monkeypatch)

    assert first.next == ("human_gate_structure",)
    assert first.interrupts, "gate 1 must raise an interrupt"
    assert first.interrupts[0].value["gate"] == "structure_review"
    assert first.values["complexity"] == "medium"
    assert first.values["structure"]["modules"][0]["name"] == "Billing"
    assert not first.values.get("task_hours")


def test_resuming_gate_one_runs_the_fan_out_and_pauses_at_gate_two(monkeypatch) -> None:
    _first, second, _final = _run_cycle(monkeypatch)

    assert second.next == ("human_gate_analysis",)
    assert second.interrupts[0].value["gate"] == "final_review"

    rows = second.values["task_hours"]
    assert len(rows) == 2, "one row per approved task"
    assert {r["task"] for r in rows} == {"Invoice PDF", "Invoice list"}
    assert all(r["estimated_hours"] == 10 for r in rows)

    estimate = second.values["estimate"]
    assert estimate["total_hours"] == 20
    assert estimate["confidence"] == "high"
    assert second.values["analysis_report"]["grounded_task_ratio"] == 1.0


def test_resuming_gate_two_completes_with_a_validated_status(monkeypatch) -> None:
    _first, _second, final = _run_cycle(monkeypatch)

    assert not final.next, "the run must reach END"
    assert final.values["status"] == "validated"
    # No duplicate task rows after two resumes: the keyed reducer did its job.
    assert len(final.values["task_hours"]) == 2
    # Every node that ran left a trace entry, each with the three pinned keys.
    assert final.values["events"]
    for event in final.values["events"]:
        assert set(event) == {"node", "label", "message"}


def test_a_rejected_gate_two_keeps_the_estimate_as_evidence(monkeypatch) -> None:
    _patch(monkeypatch)
    graph = build_live_graph(MemorySaver())
    config = {"configurable": {"thread_id": "s13l:e2"}}

    async def _flow():
        await graph.ainvoke({"transcript": TRANSCRIPT, "estimation_id": "e2"}, config)
        await graph.ainvoke(Command(resume={"approved": True}), config)
        await graph.ainvoke(Command(resume={"validated": False}), config)
        return await graph.aget_state(config)

    final = asyncio.run(_flow())
    assert final.values["status"] == "needs_review"
    assert final.values["estimate"]["total_hours"] == 20


def test_a_gate_two_override_rederives_the_totals(monkeypatch) -> None:
    """A human filling an ungrounded task must not leave a contradicting total."""
    _patch(monkeypatch)
    graph = build_live_graph(MemorySaver())
    config = {"configurable": {"thread_id": "s13l:e3"}}

    overrides = {
        "modules": [
            {
                "name": "Billing",
                "tasks": [
                    {"name": "Invoice PDF", "estimated_hours": 10},
                    {"name": "Invoice list", "estimated_hours": 40},
                ],
            }
        ]
    }

    async def _flow():
        await graph.ainvoke({"transcript": TRANSCRIPT, "estimation_id": "e3"}, config)
        await graph.ainvoke(Command(resume={"approved": True}), config)
        await graph.ainvoke(
            Command(
                resume={"validated": True, "want_proposal": False, "estimate_overrides": overrides}
            ),
            config,
        )
        return await graph.aget_state(config)

    final = asyncio.run(_flow())
    assert final.values["estimate"]["total_hours"] == 50
    assert final.values["estimate"]["grounded_task_ratio"] == 1.0
