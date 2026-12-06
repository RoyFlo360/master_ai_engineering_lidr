"""``analysis_agent`` — validates the data and writes a reliability report (Track L).

After the hours join hands over the estimate, this agent reads it and writes a short
report for the human's final review: an overall confidence, the fraction of tasks that
got grounded hours, and the specific weak points. It does NOT change the numbers — it
tells the human HOW MUCH to trust them and WHERE the estimate is soft, so the final
gate is an informed review.

The deterministic grounded-task ratio is computed here and handed to the model, so the
report's headline number is trustworthy; the model authors the prose weak points.
"""

from __future__ import annotations

import asyncio
import json

import structlog

from app.config import get_settings
from app.domain.graph.schemas import ReliabilityReport
from app.prompts.loader import render_graph_agent_system_prompt

log = structlog.get_logger()


def _grounded_ratio(estimate: dict) -> float:
    tasks = [t for m in estimate.get("modules") or [] for t in (m.get("tasks") or [])]
    if not tasks:
        return 0.0
    grounded = sum(1 for t in tasks if t.get("estimated_hours") is not None)
    return round(grounded / len(tasks), 3)


def _report_input(estimate: dict, ratio: float) -> str:
    """The evidence the reviewer reads: the tree, its hours and the ratio."""
    lines = [
        f"grounded_task_ratio: {ratio}",
        f"total_hours: {estimate.get('total_hours')}",
        f"deterministic_confidence: {estimate.get('confidence')}",
        "modules:",
    ]
    for module in estimate.get("modules") or []:
        for task in module.get("tasks") or []:
            hours = task.get("estimated_hours")
            lines.append(
                f"- {module.get('name')} / {task.get('name')}: "
                + (f"{hours}h (reliability {task.get('reliability')})" if hours is not None
                   else "NO MATCH — ungrounded")
            )
    return "\n".join(lines)


async def analysis_agent(state: dict) -> dict:
    """Re-read the estimate and publish the reliability facts the gate will use."""
    from app.dependencies import get_llm_wrapper

    settings = get_settings()
    estimate = state.get("estimate") or {}
    ratio = _grounded_ratio(estimate)

    report, _meta = await asyncio.to_thread(
        get_llm_wrapper().complete_structured,
        system_prompt=render_graph_agent_system_prompt("analysis"),
        user_message=_report_input(estimate, ratio),
        response_model=ReliabilityReport,
        model_override=settings.GRAPH_ANALYSIS_MODEL,
    )
    payload = report.model_dump()
    # The ratio is ours, not the model's: overwrite whatever it echoed back so the
    # human gate compares a number this process computed.
    payload["grounded_task_ratio"] = ratio
    log.info(
        "graph_agent_analysis",
        confidence=payload.get("overall_confidence"),
        ratio=ratio,
        weak_points=len(payload.get("weak_points") or []),
    )
    return {
        "analysis_report": payload,
        "events": [
            {
                "node": "analysis_agent",
                "label": "analysis",
                "message": f"{payload.get('overall_confidence')} confidence, "
                f"{ratio:.0%} grounded, "
                f"{len(payload.get('weak_points') or [])} weak points",
            }
        ],
    }


def render_report(report: dict) -> str:  # pragma: no cover - presentation helper
    """A compact text rendering of the report, for the CLI and the tab."""
    return json.dumps(report, indent=2, ensure_ascii=False)
