"""``proposal_agent`` (bonus) — a commercial proposal from the validated estimate.

Runs only after the final gate has VALIDATED the estimate and the human asked for a
proposal. It writes a client-facing proposal grounded strictly in the validated
estimate: no new scope, no invented numbers. Gated by ``GRAPH_PROPOSAL_ENABLED`` and
the gate-2 ``want_proposal`` flag (see ``build.route_after_gate2``).
"""

from __future__ import annotations

import asyncio

import structlog

from app.config import get_settings
from app.domain.graph.personas import persona_for
from app.domain.graph.schemas import CommercialProposal
from app.prompts.loader import render_graph_agent_system_prompt

log = structlog.get_logger()


def _proposal_input(estimate: dict, analysis_report: dict) -> str:
    lines = [
        f"total_hours: {estimate.get('total_hours')}",
        f"confidence: {estimate.get('confidence')}",
        f"reliability_summary: {(analysis_report or {}).get('summary', '')}",
        "modules:",
    ]
    for module in estimate.get("modules") or []:
        hours = [
            t.get("estimated_hours")
            for t in (module.get("tasks") or [])
            if t.get("estimated_hours")
        ]
        lines.append(
            f"  - {module.get('name')}: {len(module.get('tasks') or [])} tasks, "
            f"{sum(hours)}h total"
        )
    return "\n".join(lines)


def build_proposal(
    estimate: dict, analysis_report: dict, *, persona: str | None = None
) -> CommercialProposal:
    """Draft the proposal synchronously (the router wraps it in a thread)."""
    from app.dependencies import get_llm_wrapper

    settings = get_settings()
    base = render_graph_agent_system_prompt("proposal")
    system_prompt = base if not persona else f"{base}\n\n{persona}"
    proposal, _meta = get_llm_wrapper().complete_structured(
        system_prompt=system_prompt,
        user_message=_proposal_input(estimate, analysis_report),
        response_model=CommercialProposal,
        model_override=settings.GRAPH_PROPOSAL_MODEL,
    )
    return proposal


async def proposal_agent(state: dict) -> dict:
    """The graph node: run :func:`build_proposal` and store its dump."""
    settings = get_settings()
    persona = persona_for(
        "proposal_agent", enabled=getattr(settings, "GRAPH_PERSONAS_ENABLED", False)
    )
    proposal = await asyncio.to_thread(
        build_proposal,
        state.get("estimate") or {},
        state.get("analysis_report") or {},
        persona=persona,
    )
    log.info("graph_agent_proposal", title=proposal.title)
    return {
        "proposal": proposal.model_dump(),
        "events": [
            {"node": "proposal_agent", "label": "proposal", "message": proposal.title[:160]}
        ],
    }
