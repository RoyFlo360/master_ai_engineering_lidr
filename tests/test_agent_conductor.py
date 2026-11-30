"""The Session-13 conductor (``app/domain/agent_estimation.py``).

The cost guarantee is the contract: the recovery agent is invoked only for flagged
tasks, and the merge never overwrites a grounded row.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.config import Settings
from app.domain.agent_estimation import agent_estimate_task_hours, agent_propose_structure
from app.domain.schemas.agent_trace import AgentTrace
from app.generation.agentic.agent_schemas import AgentStructure, AgentTaskHoursRun
from app.generation.agentic.agent_schemas import AgentTaskDerivation
from app.generation.rag.schemas import (
    EstimationQuery,
    TaskHoursEstimate,
    TaskHoursResult,
)


def _hermetic(monkeypatch):
    monkeypatch.setattr(
        "app.config.get_settings",
        lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k"),
    )


def _modules():
    return [
        SimpleNamespace(
            name="Billing", tasks=[SimpleNamespace(name="Invoice PDF", description=None)]
        )
    ]


def test_grounded_tasks_never_invoke_the_agent(monkeypatch) -> None:
    _hermetic(monkeypatch)
    grounded = TaskHoursEstimate(
        module="Billing", task="Invoice PDF", has_match=True, estimated_hours=40, reliability=0.9
    )

    async def _estimate_all(modules, **kwargs):
        return TaskHoursResult(tasks=[grounded])

    def _run(*a, **k):  # pragma: no cover - must not be called
        raise AssertionError("recovery agent must not run when nothing is flagged")

    monkeypatch.setattr("app.domain.agent_estimation.estimate_all", _estimate_all)
    monkeypatch.setattr("app.domain.agent_estimation.run_task_hours_recovery_agent", _run)

    result = asyncio.run(
        agent_estimate_task_hours(_modules(), client=object(), model="gpt-4o")
    )
    assert result.tasks[0].estimated_hours == 40
    assert result.agent_trace is not None and result.agent_trace.steps == []


def test_flagged_task_is_recovered_and_merged(monkeypatch) -> None:
    _hermetic(monkeypatch)
    flagged_row = TaskHoursEstimate(module="Billing", task="Invoice PDF", has_match=False)

    async def _estimate_all(modules, **kwargs):
        return TaskHoursResult(tasks=[flagged_row])

    async def _run(flagged, **kwargs):
        assert [t.task for t in flagged] == ["Invoice PDF"]
        return AgentTaskHoursRun(
            derivations=[
                AgentTaskDerivation(
                    module="Billing", task="Invoice PDF", has_match=True,
                    estimated_hours=55, reliability=0.8,
                )
            ],
            trace=AgentTrace(),
            iterations=2,
        )

    monkeypatch.setattr("app.domain.agent_estimation.estimate_all", _estimate_all)
    monkeypatch.setattr("app.domain.agent_estimation.run_task_hours_recovery_agent", _run)

    result = asyncio.run(
        agent_estimate_task_hours(_modules(), client=object(), model="gpt-4o")
    )
    assert result.tasks[0].has_match is True
    assert result.tasks[0].estimated_hours == 55


def test_propose_structure_maps_onto_an_hourless_tree(monkeypatch) -> None:
    structure = AgentStructure(
        modules=[{"name": "Billing", "tasks": [{"name": "Invoice PDF"}]}],
        confidence="medium",
        reasoning="split",
    )

    async def _run_structure(brief, **kwargs):
        return structure, AgentTrace()

    monkeypatch.setattr("app.domain.agent_estimation.run_structure_agent", _run_structure)
    query = EstimationQuery(summary="A billing platform", search_query="billing platform")
    result = asyncio.run(
        agent_propose_structure(query, client=object(), model="gpt-4o")
    )
    assert result.estimate.modules[0].name == "Billing"
    assert result.estimate.modules[0].tasks[0].grounded is False
