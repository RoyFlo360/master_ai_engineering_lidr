"""The Session-13 wizard contracts and structure prompt (spec 025).

Unit: the models construct and a structure-only tree carries no hours; the prompt
renders from template with the brief's fields.
"""

from __future__ import annotations

from app.generation.rag.prompt_builder import build_structure_user_message
from app.generation.rag.schemas import (
    EstimationQuery,
    GenerateResult,
    StructureEstimate,
    TaskItem,
    WorkModule,
)


def _query() -> EstimationQuery:
    return EstimationQuery(
        summary="A logistics platform with a billing module.",
        search_query="logistics billing platform",
        technologies=["Python", "FastAPI"],
    )


def test_a_structure_tree_has_modules_and_tasks_but_no_hours() -> None:
    module = WorkModule(
        name="Billing",
        description="Invoices and payments",
        tasks=[TaskItem(name="Invoice PDF"), TaskItem(name="Checkout")],
    )
    structure = StructureEstimate(summary="Logistics platform", modules=[module])
    result = GenerateResult(estimate=structure)
    assert result.estimate.modules[0].tasks[0].grounded is False
    assert not hasattr(result.estimate.modules[0].tasks[0], "estimated_hours")


def test_generate_result_defaults_agent_trace_to_none() -> None:
    result = GenerateResult(estimate=StructureEstimate(summary="X"))
    assert result.agent_trace is None


def test_structure_user_message_renders_the_brief() -> None:
    text = build_structure_user_message(_query())
    assert "logistics billing platform" in text
    assert "Python" in text
