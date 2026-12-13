"""The competition pattern (spec 031, Track 0): two estimators disagree, on purpose.

Where ``estimate_generator`` produces ONE consolidated number, this runs TWO estimators
with substantively different priors and then a synthesizer that turns their disagreement
into information. The shape is a fan-out / fan-in::

              +--> conservative_estimator --+
    START ----+                             +--> synthesizer --> END
              +--> aggressive_estimator ----+
                (both in the SAME superstep)

* **Parallel** — the two estimators are reached by two edges from ``START`` and run in
  the same LangGraph superstep. Neither sees the other's proposal; that independence is
  what makes the divergence meaningful rather than an echo.
* **Fan-in by reducer** — both write to ``proposals: Annotated[list, operator.add]``, so
  the synthesizer receives both regardless of which finished first.

The prompts are NOT "the same brief, one cautious / one bold". They apply DIFFERENT
criteria, and they live in ``app/prompts/graph_agents/v1/competition_*.j2`` — never as
module-level string constants, per the repo's prompt rule.

``compute_divergence`` is PURE ARITHMETIC: the model never judges how far apart the two
are, because "how uncertain is this project" must be reproducible and unit-testable. The
synthesizer is explicitly forbidden from averaging — it returns a range.

The whole subgraph is invoked from inside the supervisor's estimate node (see
``agents.competitive_estimate_generator``), so it stays one leg of the vertical trace
rather than a second graph to reason about.

Hours, not engineer-days: the repo's unit throughout.
"""

from __future__ import annotations

import asyncio
import operator
from typing import Annotated, Optional

import structlog
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from app.config import get_settings
from app.domain.graph.schemas import EstimateProposal, SynthesizedEstimate
from app.prompts.loader import render_graph_agent_system_prompt

log = structlog.get_logger()

__all__ = [
    "COMPETITION_GRAPH",
    "CompetitionState",
    "SynthesizedEstimate",
    "aggressive_estimator",
    "build_competition_subgraph",
    "compute_divergence",
    "conservative_estimator",
    "synthesizer",
]


class CompetitionState(TypedDict, total=False):
    """The subgraph's private state.

    ``brief`` is the shared evidence both estimators read; ``proposals`` accumulates
    their independent outputs; the synthesizer writes ``divergence`` and ``synthesis``.
    """

    brief: str
    proposals: Annotated[list[dict], operator.add]
    divergence: Optional[dict]
    synthesis: Optional[dict]


def _wrapper():
    """The LLM wrapper — imported here so a test can patch the dependency factory."""
    from app.dependencies import get_llm_wrapper

    return get_llm_wrapper()


def _proposal_lines(proposals: list[dict]) -> str:
    lines: list[str] = []
    for proposal in proposals:
        assumptions = "; ".join(proposal.get("assumptions") or []) or "-"
        risks = "; ".join(proposal.get("risks") or []) or "-"
        lines.append(
            f"- [{proposal.get('stance')}] total = {proposal.get('total_hours')} hours\n"
            f"    assumptions: {assumptions}\n"
            f"    risks: {risks}"
        )
    return "\n".join(lines)


def compute_divergence(proposals: list[dict]) -> dict:
    """How far apart the two estimates are — PURE ARITHMETIC, no model judgement.

    Returns ``low``/``high``/``spread`` (hours), a normalised ``ratio``
    (``spread / midpoint``) and a coarse ``level`` label. The ratio is what the
    confidence penalty scales by, so it must be reproducible: this function never calls
    an LLM, never reads a clock, and is unit-tested on its own.
    """
    totals = [
        int(p["total_hours"]) for p in proposals if p.get("total_hours") is not None
    ]
    if len(totals) < 2:
        only = totals[0] if totals else 0
        return {"low": only, "high": only, "spread": 0, "ratio": 0.0, "level": "low"}

    low, high = min(totals), max(totals)
    spread = high - low
    midpoint = (low + high) / 2
    ratio = (spread / midpoint) if midpoint else 0.0
    level = "high" if ratio >= 0.5 else "medium" if ratio >= 0.2 else "low"
    return {
        "low": low,
        "high": high,
        "spread": spread,
        "ratio": round(ratio, 3),
        "level": level,
    }


async def _estimate(stance: str, prompt_stage: str, brief: str) -> dict:
    """Run one estimator. Self-wires the wrapper so tests patch the same seam."""
    settings = get_settings()
    proposal, _meta = await asyncio.to_thread(
        _wrapper().complete_structured,
        system_prompt=render_graph_agent_system_prompt(prompt_stage),
        user_message=brief,
        response_model=EstimateProposal,
        model_override=settings.GRAPH_GENERATION_MODEL,
    )
    data = proposal.model_dump()
    # Trust the prompt but pin the label — the two nodes must be distinguishable in the
    # accumulated ``proposals`` list regardless of what the model set.
    data["stance"] = stance
    return data


async def conservative_estimator(state: CompetitionState) -> dict:
    """The risk-first stance: integration friction, vague scope, certification cost."""
    proposal = await _estimate("conservative", "competition_conservative", state["brief"])
    log.info("competition_conservative", total_hours=proposal.get("total_hours"))
    return {"proposals": [proposal]}


async def aggressive_estimator(state: CompetitionState) -> dict:
    """The reuse-first stance: historical analogs, closed scope, a competent team."""
    proposal = await _estimate("aggressive", "competition_aggressive", state["brief"])
    log.info("competition_aggressive", total_hours=proposal.get("total_hours"))
    return {"proposals": [proposal]}


async def synthesizer(state: CompetitionState) -> dict:
    """Turn two proposals + their divergence into a range. Never an average."""
    settings = get_settings()
    proposals = state.get("proposals") or []
    divergence = compute_divergence(proposals)  # arithmetic, before the model runs

    user_message = (
        f"{_proposal_lines(proposals)}\n\n"
        f"Arithmetic divergence: spread = {divergence['spread']} hours "
        f"(low {divergence['low']}, high {divergence['high']}), "
        f"ratio = {divergence['ratio']} ({divergence['level']})."
    )
    synthesis, _meta = await asyncio.to_thread(
        _wrapper().complete_structured,
        system_prompt=render_graph_agent_system_prompt("competition_synthesizer"),
        user_message=user_message,
        response_model=SynthesizedEstimate,
        model_override=settings.GRAPH_GENERATION_MODEL,
    )
    log.info(
        "competition_synthesis",
        low=synthesis.low,
        high=synthesis.high,
        divergence=divergence["ratio"],
    )
    return {"divergence": divergence, "synthesis": synthesis.model_dump()}


def build_competition_subgraph():
    """Compile the fan-out / fan-in competition subgraph (no checkpointer needed).

    Invoked as a pure sub-computation from the supervisor's estimate node, so it runs to
    completion in one ``ainvoke`` and never pauses. The two ``START ->`` edges are the
    parallelism; ``operator.add`` on ``proposals`` is the join.
    """
    builder = StateGraph(CompetitionState)
    builder.add_node("conservative_estimator", conservative_estimator)
    builder.add_node("aggressive_estimator", aggressive_estimator)
    builder.add_node("synthesizer", synthesizer)

    builder.add_edge(START, "conservative_estimator")
    builder.add_edge(START, "aggressive_estimator")
    builder.add_edge("conservative_estimator", "synthesizer")
    builder.add_edge("aggressive_estimator", "synthesizer")
    builder.add_edge("synthesizer", END)
    return builder.compile()


# Compiled once at import. The estimator nodes self-wire ``get_llm_wrapper`` at call
# time, so a single compiled instance is safe to reuse across runs and tests.
COMPETITION_GRAPH = build_competition_subgraph()
