"""``classifier_agent`` — the live flow's entry agent (Track L).

Reads the raw meeting transcript and does two jobs in one structured call: it judges
how COMPLEX the estimation will be (which the graph maps to the structure agent's
reasoning effort) and REFORMULATES the transcript into a clean, self-contained brief
every later agent reads.

It then performs an explicit HANDOVER to ``structure_agent`` via ``Command(goto=…,
update=…)`` — passing control AND the state it produced.
"""

from __future__ import annotations

import asyncio
from time import perf_counter

import structlog
from langgraph.types import Command

from app.config import get_settings
from app.domain.graph.schemas import ComplexityClassification
from app.prompts.loader import render_graph_agent_system_prompt

log = structlog.get_logger()


async def classifier_agent(state: dict) -> Command:
    """Transcript → (complexity, reformulated brief) → handover to ``structure_agent``."""
    from app.dependencies import get_llm_wrapper

    settings = get_settings()
    step = state.get("supervisor_steps") or state.get("step") or 0
    started = perf_counter()

    classification, _meta = await asyncio.to_thread(
        get_llm_wrapper().complete_structured,
        system_prompt=render_graph_agent_system_prompt("classifier"),
        user_message=state.get("transcript") or "",
        response_model=ComplexityClassification,
        model_override=settings.GRAPH_CLASSIFIER_MODEL,
    )
    log.info(
        "graph_agent_classifier",
        complexity=classification.complexity,
        brief_chars=len(classification.reformulated_transcript),
    )
    return Command(
        goto="structure_agent",
        update={
            "complexity": classification.complexity,
            "reformulated_transcript": classification.reformulated_transcript,
            "events": [
                {
                    "node": "classifier_agent",
                    "label": "complexity",
                    "message": f"{classification.complexity} — "
                    f"{classification.reasoning[:160]} ({int((perf_counter() - started) * 1000)} ms)",
                }
            ],
            "step": step,
        },
    )
