"""Conductor for the Session-13 two-phase agent (structure + hours recovery).

This is the one place the ``agentic`` loop and ``rag``'s retrieval / per-task
consensus meet, so it lives in ``app/domain`` (``rules/development.md``: siblings
compose only in a conductor). It wires:

* :func:`agent_propose_structure` — phase 1. Runs the structure agent and maps its
  rag-free ``AgentStructure`` onto our ``StructureEstimate`` (no hours).
* :func:`agent_estimate_task_hours` — phase 2, HYBRID. Runs the deterministic
  per-task consensus first, then hands ONLY the flagged tasks to the reason→act
  recovery loop, and merges what the agent recovers back in. The agent is never
  invoked when nothing needs recovery.

The async client is injected by the router (never imported here), so the conductor
stays out of the composition root.
"""

from __future__ import annotations

import structlog

from app.domain.schemas.agent_trace import AgentTrace
from app.generation.agentic.agent_loop import (
    run_structure_agent,
    run_task_hours_recovery_agent,
)
from app.generation.agentic.agent_schemas import AgentTaskRef
from app.generation.rag.agent_retrieval import make_retrieval_backend
from app.generation.rag.prompt_builder import build_structure_user_message
from app.generation.rag.schemas import (
    GenerateResult,
    StructureEstimate,
    TaskHoursEstimate,
    TaskHoursResult,
    TaskItem,
    WorkModule,
)
from app.generation.rag.task_hours import distance_weighted_consensus, estimate_all

log = structlog.get_logger(__name__)


def _structure_to_estimate(structure, query) -> StructureEstimate:
    """Map the agent's rag-free structure onto the wizard's structure contract."""
    modules = [
        WorkModule(
            name=module.name,
            description=module.description,
            tasks=[
                TaskItem(
                    name=task.name,
                    description=task.description,
                    grounded=False,
                    sources=[],
                )
                for task in module.tasks
            ],
        )
        for module in structure.modules
    ]
    summary = getattr(query, "summary", None) or structure.reasoning or "Proposed structure"
    return StructureEstimate(
        summary=summary,
        modules=modules,
        confidence=structure.confidence,
        reasoning=structure.reasoning,
    )


async def agent_propose_structure(
    query,
    *,
    client,
    model: str,
    reasoning_effort: str = "medium",
    persona: str | None = None,
) -> GenerateResult:
    """Phase 1 — the agent proposes the module → task structure for the brief."""
    brief = build_structure_user_message(query)
    structure, trace = await run_structure_agent(
        brief,
        client=client,
        model=model,
        reasoning_effort=reasoning_effort,
        persona=persona,
    )
    return GenerateResult(estimate=_structure_to_estimate(structure, query), agent_trace=trace)


def _flag_reason(estimate: TaskHoursEstimate) -> str | None:
    """Why (if at all) a deterministic estimate is worth handing to the agent."""
    from app.config import get_settings

    if not estimate.has_match:
        return "no historical analogue under the distance threshold"
    if estimate.hours_range is not None:
        return "historical analogues contradict (a range, not a point)"
    threshold = get_settings().TASK_HOURS_LOW_RELIABILITY
    if estimate.reliability is not None and estimate.reliability < threshold:
        return f"low reliability ({estimate.reliability})"
    return None


async def agent_estimate_task_hours(
    modules: list,
    *,
    client,
    model: str,
    reasoning_effort: str = "medium",
    max_iterations: int = 10,
    top_k: int | None = None,
    distance_threshold: float | None = None,
    persona: str | None = None,
) -> TaskHoursResult:
    """Phase 2 — deterministic per-task hours, then agent recovery on flagged tasks."""
    base = await estimate_all(modules, top_k=top_k, distance_threshold=distance_threshold)

    descriptions = {
        (module.name, task.name): getattr(task, "description", None)
        for module in modules
        for task in module.tasks
    }
    flagged: list[AgentTaskRef] = []
    for estimate in base.tasks:
        reason = _flag_reason(estimate)
        if reason is None:
            continue
        flagged.append(
            AgentTaskRef(
                module=estimate.module,
                task=estimate.task,
                description=descriptions.get((estimate.module, estimate.task)),
                reason=reason,
            )
        )

    if not flagged or client is None:
        # Nothing to recover (or no client): return the deterministic result with
        # an empty trace so the caller can say "no recovery was needed".
        return TaskHoursResult(tasks=base.tasks, agent_trace=AgentTrace())

    log.info("agent_hours_recovery_flagged", flagged=len(flagged), total=len(base.tasks))
    run = await run_task_hours_recovery_agent(
        flagged,
        client=client,
        model=model,
        reasoning_effort=reasoning_effort,
        max_iterations=max_iterations,
        retrieval_backend=make_retrieval_backend(top_k, distance_threshold),
        consensus_fn=distance_weighted_consensus,
        persona=persona,
    )

    # Merge: overwrite only the tasks the agent actually grounded.
    recovered = {
        (d.module, d.task): d
        for d in run.derivations
        if d.has_match and d.estimated_hours is not None
    }
    merged: list[TaskHoursEstimate] = []
    for estimate in base.tasks:
        derivation = recovered.get((estimate.module, estimate.task))
        if derivation is None:
            merged.append(estimate)
            continue
        merged.append(
            estimate.model_copy(
                update={
                    "estimated_hours": derivation.estimated_hours,
                    "reliability": derivation.reliability,
                    "has_match": True,
                    "hours_range": None,
                }
            )
        )
    log.info(
        "agent_hours_recovery_merged",
        flagged=len(flagged),
        recovered=len(recovered),
        stopped_reason=run.stopped_reason,
    )
    return TaskHoursResult(tasks=merged, agent_trace=run.trace)
