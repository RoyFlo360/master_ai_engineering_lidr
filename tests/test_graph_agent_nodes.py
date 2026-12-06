"""The live agent nodes — pure ``state -> partial update`` (Track L, Level 2).

Every node self-wires its dependency (``get_llm_wrapper``, ``estimate_one``,
``make_retrieval_backend``) through a module-level import, so a test monkeypatches
that symbol and the node runs network-free. The assertions are about the *contract*
of each node: which keys it writes, the shape it writes, and that it never invents a
number when the corpus has nothing to say.
"""

from __future__ import annotations

import asyncio

from app.config import Settings
from app.domain.graph.schemas import ComplexityClassification, ReliabilityReport, WeakPoint
from app.domain.schemas.agent_trace import AgentTrace
from app.generation.agentic.agent_schemas import (
    AgentStructure,
    AgentTaskDerivation,
    AgentTaskHoursRun,
    AgentTaskNode,
    AgentModuleNode,
)
from app.generation.rag.schemas import TaskHoursEstimate


def _settings():
    return Settings(_env_file=None, DEEPSEEK_API_KEY="k")


class _FakeWrapper:
    def __init__(self) -> None:
        self.calls: list[tuple[str, type]] = []

    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        self.calls.append((system_prompt, response_model))
        if response_model is ComplexityClassification:
            return (
                ComplexityClassification(
                    complexity="medium",
                    reformulated_transcript="Build a billing service with invoice PDFs.",
                    reasoning="two components",
                ),
                {},
            )
        if response_model is ReliabilityReport:
            return (
                ReliabilityReport(
                    overall_confidence="medium",
                    grounded_task_ratio=0.5,
                    weak_points=[WeakPoint(area="Search", issue="no analogue", severity="high")],
                    summary="Half of the tasks are grounded.",
                ),
                {},
            )
        raise AssertionError(f"unexpected response_model {response_model!r}")


def _patch_wrapper(monkeypatch) -> _FakeWrapper:
    wrapper = _FakeWrapper()
    monkeypatch.setattr("app.config.get_settings", _settings)
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: wrapper)
    return wrapper


def _task_hours(module, task, hours, reliability=0.8, has_match=True, hours_range=None):
    return TaskHoursEstimate(
        module=module,
        task=task,
        description=None,
        estimated_hours=hours,
        reliability=reliability,
        has_match=has_match,
        hours_range=hours_range,
    )


# --------------------------------------------------------------------------- #
# classifier_agent                                                            #
# --------------------------------------------------------------------------- #
def test_classifier_writes_complexity_and_a_reformulated_brief(monkeypatch) -> None:
    from app.domain.graph.agents.classifier import classifier_agent

    wrapper = _patch_wrapper(monkeypatch)
    command = asyncio.run(classifier_agent({"transcript": "T" * 200, "estimation_id": "e1"}))

    assert command.goto == "structure_agent"
    assert command.update["complexity"] == "medium"
    assert command.update["reformulated_transcript"].startswith("Build a billing service")
    assert len(command.update["events"]) == 1
    assert wrapper.calls[0][1] is ComplexityClassification


# --------------------------------------------------------------------------- #
# structure_agent                                                             #
# --------------------------------------------------------------------------- #
def test_structure_agent_dumps_a_module_tree_with_no_hours(monkeypatch) -> None:
    from app.domain.graph.agents import structure as structure_module

    async def _fake_run_structure_agent(brief, *, client, model, reasoning_effort="medium", persona=None):
        return (
            AgentStructure(
                modules=[
                    AgentModuleNode(
                        name="Billing",
                        tasks=[AgentTaskNode(name="Invoice PDF", description="render")],
                    )
                ],
                confidence="high",
                reasoning="one module",
            ),
            None,
        )

    monkeypatch.setattr("app.config.get_settings", _settings)
    monkeypatch.setattr(
        "app.domain.graph.agents.structure.run_structure_agent", _fake_run_structure_agent
    )
    monkeypatch.setattr(
        "app.domain.graph.agents.structure.get_async_openai_client", lambda: object()
    )

    update = asyncio.run(
        structure_module.structure_agent(
            {
                "transcript": "T" * 200,
                "reformulated_transcript": "brief",
                "complexity": "high",
            }
        )
    )
    assert update["structure"]["modules"][0]["name"] == "Billing"
    assert update["structure"]["modules"][0]["tasks"][0]["name"] == "Invoice PDF"
    # No hours anywhere in the structure: that is the next agent's job.
    assert "estimated_hours" not in update["structure"]["modules"][0]["tasks"][0]


# --------------------------------------------------------------------------- #
# estimate_task_hours (fan-out branch)                                        #
# --------------------------------------------------------------------------- #
def test_the_fan_out_branch_writes_a_one_element_task_hours_list(monkeypatch) -> None:
    from app.domain.graph.agents import hours as hours_module

    async def _fake_estimate_one(module, name, description, **kwargs):
        return _task_hours(module, name, 12)

    monkeypatch.setattr("app.config.get_settings", _settings)
    monkeypatch.setattr("app.domain.graph.agents.hours.estimate_one", _fake_estimate_one)

    update = asyncio.run(
        hours_module.estimate_task_hours(
            {"module": "Billing", "task": "Invoice PDF", "description": "render"}
        )
    )
    assert len(update["task_hours"]) == 1
    row = update["task_hours"][0]
    assert row["module"] == "Billing"
    assert row["task"] == "Invoice PDF"
    assert row["estimated_hours"] == 12


def test_the_fan_out_branch_never_invents_hours_without_a_match(monkeypatch) -> None:
    from app.domain.graph.agents import hours as hours_module

    async def _fake_estimate_one(module, name, description, **kwargs):
        return _task_hours(module, name, None, reliability=None, has_match=False)

    monkeypatch.setattr("app.config.get_settings", _settings)
    monkeypatch.setattr("app.domain.graph.agents.hours.estimate_one", _fake_estimate_one)

    update = asyncio.run(
        hours_module.estimate_task_hours({"module": "QKD", "task": "HSM driver", "description": None})
    )
    row = update["task_hours"][0]
    assert row["estimated_hours"] is None
    assert row["has_match"] is False


# --------------------------------------------------------------------------- #
# recover_and_handover (join)                                                 #
# --------------------------------------------------------------------------- #
def test_the_join_skips_recovery_when_nothing_is_flagged(monkeypatch) -> None:
    from app.domain.graph.agents import hours as hours_module

    calls: list = []

    async def _fake_recovery(flagged, **kwargs):  # pragma: no cover - must not run
        calls.append(flagged)
        raise AssertionError("the recovery agent must not run when nothing is flagged")

    monkeypatch.setattr("app.config.get_settings", _settings)
    monkeypatch.setattr(
        "app.domain.graph.agents.hours.run_task_hours_recovery_agent", _fake_recovery
    )

    state = {
        "estimation_id": "e1",
        "approved_modules": [
            {"name": "Billing", "tasks": [{"name": "Invoice PDF", "description": "render"}]}
        ],
        "task_hours": [
            {"module": "Billing", "task": "Invoice PDF", "estimated_hours": 12,
             "reliability": 0.8, "has_match": True},
        ],
    }
    command = asyncio.run(hours_module.recover_and_handover(state))

    assert calls == []
    assert command.goto == "analysis_agent"
    assert command.update["estimate"]["total_hours"] == 12
    assert command.update["estimate"]["confidence"] == "high"


def test_the_join_hands_only_the_flagged_tasks_to_recovery(monkeypatch) -> None:
    from app.domain.graph.agents import hours as hours_module

    seen: list = []

    async def _fake_recovery(flagged, **kwargs):
        seen.extend(flagged)
        return AgentTaskHoursRun(
            derivations=[
                AgentTaskDerivation(
                    module="Search", task="Index", has_match=True, estimated_hours=20, reliability=0.7
                )
            ],
            trace=AgentTrace(),
            iterations=2,
        )

    monkeypatch.setattr("app.config.get_settings", _settings)
    monkeypatch.setattr(
        "app.domain.graph.agents.hours.run_task_hours_recovery_agent", _fake_recovery
    )
    monkeypatch.setattr(
        "app.domain.graph.agents.hours.get_async_openai_client", lambda: object()
    )

    state = {
        "estimation_id": "e1",
        "approved_modules": [
            {"name": "Billing", "tasks": [{"name": "Invoice PDF"}]},
            {"name": "Search", "tasks": [{"name": "Index"}]},
        ],
        "task_hours": [
            {"module": "Billing", "task": "Invoice PDF", "estimated_hours": 12,
             "reliability": 0.8, "has_match": True},
            {"module": "Search", "task": "Index", "estimated_hours": None,
             "reliability": None, "has_match": False},
        ],
    }
    command = asyncio.run(hours_module.recover_and_handover(state))

    # Only the ungrounded task went to the agent — the grounded one did not.
    assert [(t.module, t.task) for t in seen] == [("Search", "Index")]
    assert command.update["estimate"]["total_hours"] == 32
    assert command.update["estimate"]["grounded_task_ratio"] == 1.0


# --------------------------------------------------------------------------- #
# analysis_agent                                                             #
# --------------------------------------------------------------------------- #
def test_analysis_agent_reports_the_deterministic_grounded_ratio(monkeypatch) -> None:
    from app.domain.graph.agents.analysis import analysis_agent

    wrapper = _patch_wrapper(monkeypatch)
    state = {
        "estimation_id": "e1",
        "estimate": {
            "modules": [
                {
                    "name": "Billing",
                    "tasks": [
                        {"name": "Invoice PDF", "estimated_hours": 12},
                        {"name": "Search", "estimated_hours": None},
                    ],
                }
            ],
            "total_hours": 12,
            "grounded_task_ratio": 0.5,
            "confidence": "medium",
        },
    }
    update = asyncio.run(analysis_agent(state))

    assert update["analysis_report"]["overall_confidence"] == "medium"
    assert update["analysis_report"]["grounded_task_ratio"] == 0.5
    assert update["analysis_report"]["weak_points"][0]["area"] == "Search"
    # The ratio is computed here and handed to the model; the model does not invent it.
    assert wrapper.calls[0][1] is ReliabilityReport
