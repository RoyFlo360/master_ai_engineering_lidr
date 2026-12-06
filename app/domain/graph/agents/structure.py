"""``structure_agent`` — proposes the module → task breakdown (Track L).

Reuses the Session-12 phase-1 agent verbatim (``run_structure_agent``): one
Responses-API call over the reformulated brief that returns an ``AgentStructure``
(modules → tasks, no hours, no sources). The classifier's ``complexity`` is mapped to
the agent's reasoning effort, so a richer transcript gets more thinking budget.

The gpt-5 agent is natively async, so it is awaited directly — not wrapped in
``asyncio.to_thread`` (that is for the sync ``LLMWrapper`` path the other agents use).
"""

from __future__ import annotations

import structlog

from app.config import get_settings
from app.domain.graph.personas import persona_for
from app.generation.agentic.agent_loop import run_structure_agent
from app.prompts.loader import render_agent_structure_prompt  # noqa: F401  (re-exported seam)

log = structlog.get_logger()


def get_async_openai_client():
    """The app's async OpenAI client — a module-level seam so tests can replace it."""
    from app.dependencies import get_async_openai_client as _factory

    return _factory()


def _effort_for_complexity(complexity: str | None) -> str:
    """Map the classifier's complexity to a reasoning effort (data, not a branch)."""
    settings = get_settings()
    mapping = getattr(settings, "GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY", None) or {}
    return mapping.get(complexity or "medium", settings.AGENT_REASONING_EFFORT)


async def structure_agent(state: dict) -> dict:
    """Reformulated brief → module→task structure (reuses the S12 structure agent)."""
    settings = get_settings()
    client = get_async_openai_client()
    if client is None:
        raise RuntimeError("Async OpenAI client is not available (no OpenAI key).")

    brief = (
        state.get("reformulated_transcript")
        or state.get("transcript")
        or ""
    )
    effort = _effort_for_complexity(state.get("complexity"))
    persona = persona_for(
        "structure_agent", enabled=getattr(settings, "GRAPH_PERSONAS_ENABLED", False)
    )
    structure, _trace = await run_structure_agent(
        brief,
        client=client,
        model=settings.AGENT_MODEL,
        reasoning_effort=effort,
        persona=persona,
    )
    payload = structure.model_dump() if hasattr(structure, "model_dump") else dict(structure)
    modules = payload.get("modules") or []
    log.info(
        "graph_agent_structure",
        modules=len(modules),
        tasks=sum(len(m.get("tasks") or []) for m in modules),
    )
    return {
        "structure": payload,
        "events": [
            {
                "node": "structure_agent",
                "label": "structure",
                "message": f"{len(modules)} modules / "
                f"{sum(len(m.get('tasks') or []) for m in modules)} tasks",
            }
        ],
    }
