"""Per-task hours: the ``Send`` fan-out branch and the recovery join (Track L).

Two nodes cooperate:

* ``estimate_task_hours`` is the FAN-OUT BRANCH. The graph dispatches one ``Send``
  per approved task, so many copies run in parallel, each doing a single deterministic
  search over the historical-task corpus (reuses ``task_hours.estimate_one``). Each
  branch returns a one-element ``task_hours`` list; the keyed ``merge_task_hours``
  reducer accumulates them idempotently, so a re-entered branch replaces rather than
  duplicates.

* ``recover_and_handover`` is the JOIN, run once after every branch settles. It flags
  the doubtful tasks (no match / contradictory range / low reliability) and, only if
  any, runs the Session-12 agentic recovery loop ONCE over the batch. Recovery lives
  in the join, not in each branch, so gpt-5 concurrency is bounded to one loop.

All reusable primitives are imported at module level so tests and offline runs can
swap them.
"""

from __future__ import annotations

import structlog
from langgraph.types import Command

from app.config import get_settings
from app.domain.graph.agents._common import build_estimate, flag_reason
from app.domain.graph.personas import persona_for
from app.generation.agentic.agent_loop import run_task_hours_recovery_agent
from app.generation.agentic.agent_schemas import AgentTaskRef
from app.generation.rag.task_hours import estimate_one

log = structlog.get_logger()


def get_async_openai_client():
    """The app's async OpenAI client — a module-level seam so tests can replace it."""
    from app.dependencies import get_async_openai_client as _factory

    return _factory()


async def estimate_task_hours(state: dict) -> dict:
    """FAN-OUT BRANCH: derive hours for ONE task (the ``Send`` arg is the state)."""
    settings = get_settings()
    module = state.get("module") or ""
    task = state.get("task") or ""
    description = state.get("description")

    row = await estimate_one(
        module,
        task,
        description,
        top_k=settings.TASK_HOURS_TOP_K,
        distance_threshold=settings.TASK_HOURS_DISTANCE_THRESHOLD,
        synthesis=settings.SYNTHESIS_ENABLED,
        contradiction_threshold=settings.TASK_HOURS_CONTRADICTION_THRESHOLD,
    )
    payload = row.model_dump()
    log.info(
        "graph_agent_task_hours",
        module=module,
        task=task,
        has_match=payload.get("has_match"),
        hours=payload.get("estimated_hours"),
    )
    return {
        "task_hours": [payload],
        "events": [
            {
                "node": "estimate_task_hours",
                "label": "task_hours",
                "message": f"{module} / {task}: "
                + (
                    f"{payload['estimated_hours']}h (reliability {payload.get('reliability')})"
                    if payload.get("has_match")
                    else "no analogue"
                ),
            }
        ],
    }


async def recover_and_handover(state: dict) -> Command:
    """JOIN: recover flagged tasks once, build the estimate, hand over to analysis."""
    settings = get_settings()
    approved = state.get("approved_modules") or []
    rows: list[dict] = list(state.get("task_hours") or [])

    flagged = [
        AgentTaskRef(
            module=row.get("module") or "",
            task=row.get("task") or "",
            description=row.get("description"),
            reason=reason,
        )
        for row in rows
        if (reason := flag_reason(row)) is not None
    ]

    recovered = 0
    if flagged:
        client = get_async_openai_client()
        if client is None:
            raise RuntimeError("Async OpenAI client is not available (no OpenAI key).")
        persona = persona_for(
            "recover_and_handover",
            enabled=getattr(settings, "GRAPH_PERSONAS_ENABLED", False),
        )
        run = await run_task_hours_recovery_agent(
            flagged,
            client=client,
            model=settings.AGENT_MODEL,
            reasoning_effort=settings.AGENT_REASONING_EFFORT,
            max_iterations=settings.AGENT_MAX_ITERATIONS,
            consensus_fn=_consensus(),
            persona=persona,
        )
        by_key = {(row.get("module"), row.get("task")): row for row in rows}
        for derivation in getattr(run, "derivations", []) or []:
            key = (derivation.module, derivation.task)
            current = dict(by_key.get(key) or {"module": derivation.module, "task": derivation.task})
            current.update(
                {
                    "estimated_hours": derivation.estimated_hours,
                    "reliability": derivation.reliability,
                    "has_match": derivation.has_match,
                }
            )
            by_key[key] = current
            recovered += 1
        rows = list(by_key.values())

    estimate = build_estimate(approved, rows)
    log.info(
        "graph_agent_recover_and_handover",
        flagged=len(flagged),
        recovered=recovered,
        total_hours=estimate["total_hours"],
        confidence=estimate["confidence"],
    )
    return Command(
        goto="analysis_agent",
        update={
            "task_hours": rows,
            "estimate": estimate,
            "events": [
                {
                    "node": "recover_and_handover",
                    "label": "estimate",
                    "message": f"{estimate['total_hours']}h over "
                    f"{sum(len(m['tasks']) for m in estimate['modules'])} tasks "
                    f"(confidence {estimate['confidence']}, "
                    f"{len(flagged)} flagged, {recovered} recovered)",
                }
            ],
        },
    )


def _consensus():
    """The distance-weighted consensus the recovery agent's tool calls."""
    from app.generation.rag.task_hours import distance_weighted_consensus

    return distance_weighted_consensus
