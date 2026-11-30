"""``POST /v1/estimate/agent`` — the hand-written agent behind HTTP (Session 12).

The business backend sends a transcript and receives the structured estimate plus
the trace; the loop is invisible to it, exactly as the brief describes. The route
maps deployment problems to honest statuses: no OpenAI key is a 503 (the agent
needs the Responses API specifically), a provider failure is a 502 with no
exception text.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.dependencies import get_async_openai_client
from app.generation.agentic.agent_loop import run_estimation_agent
from app.generation.agentic.agent_schemas import (
    AgentEstimate,
    AgentRunResult,
    AgentTrace,
    AgentUsage,
)
from app.prompts.loader import render_agent_prompt
from app.services.llm_wrapper import _estimate_cost

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1/estimate", tags=["estimate-agent"])

MIN_TRANSCRIPT_CHARS = 100
MAX_TRANSCRIPT_CHARS = 50_000

#: Models the agent may be pointed at. Anything else is refused rather than
#: billed, so a typo cannot spend money on an unexpected model.
ALLOWED_AGENT_MODELS = frozenset({"gpt-5-mini", "gpt-5", "gpt-4o-mini"})


class AgentEstimateRequest(BaseModel):
    """Body of ``POST /v1/estimate/agent``."""

    model_config = {"extra": "forbid"}

    transcript: str = Field(min_length=MIN_TRANSCRIPT_CHARS, max_length=MAX_TRANSCRIPT_CHARS)
    max_iterations: int = Field(default=10, ge=1, le=50)
    top_k: int | None = Field(default=None, ge=1, le=50)
    model: str | None = None


class AgentEstimateResponse(BaseModel):
    """What the agent returns: the estimate, the trace, and the run facts."""

    estimate: AgentEstimate | None
    trace: AgentTrace
    iterations: int = Field(ge=0)
    stopped_reason: str
    usage: AgentUsage | None = None
    message: str | None = Field(
        default=None,
        description="Why no estimate was produced, when the run refused one "
        "(stopped_reason='out_of_scope') or the final parse failed.",
    )


def _validate_model(model: str | None) -> str:
    settings = get_settings()
    chosen = model or settings.AGENT_MODEL
    if chosen not in ALLOWED_AGENT_MODELS:
        raise HTTPException(
            status_code=422,
            detail=f"model {chosen!r} is not an allowed agent model.",
        )
    return chosen


def _price(model: str, usage: AgentUsage | None) -> AgentUsage | None:
    if usage is None:
        return None
    cost = _estimate_cost(model, usage.tokens_in, usage.tokens_out)
    return usage.model_copy(update={"cost_usd": cost})


def _usage_of(result: AgentRunResult) -> AgentUsage | None:
    return result.usage


@router.post("/agent", response_model=AgentEstimateResponse)
async def estimate_agent(payload: AgentEstimateRequest) -> AgentEstimateResponse:
    """Run the manual agent loop over a transcript."""
    settings = get_settings()
    model = _validate_model(payload.model)

    client = get_async_openai_client()
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="The agent needs an OpenAI API key for the Responses API.",
        )

    system_prompt, final_instruction = render_agent_prompt()
    max_iterations = payload.max_iterations or settings.AGENT_MAX_ITERATIONS

    try:
        result = await run_estimation_agent(
            payload.transcript,
            client=client,
            model=model,
            system_prompt=system_prompt,
            final_instruction=final_instruction,
            reasoning_effort=settings.AGENT_REASONING_EFFORT,
            max_iterations=max_iterations,
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - a provider failure is a 502, not a 500
        log.error("agent_route_failed", error_type=type(exc).__name__)
        raise HTTPException(status_code=502, detail="The agent run failed upstream.") from exc

    return AgentEstimateResponse(
        estimate=result.estimate,
        trace=result.trace,
        iterations=result.iterations,
        stopped_reason=result.stopped_reason,
        usage=_price(model, _usage_of(result)),
        message=result.message,
    )


# --------------------------------------------------------------------------- #
# Session 13 — the two-phase agent driving the estimation wizard.             #
# --------------------------------------------------------------------------- #
from app.generation.rag.schemas import (  # noqa: E402 — grouped with the S13 routes
    AgentHoursRequest,
    AgentStructureRequest,
    GenerateResult,
    TaskHoursResult,
)


def _require_client():
    client = get_async_openai_client()
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="The agent needs an OpenAI API key for the Responses API.",
        )
    return client


@router.post("/agent/structure", response_model=GenerateResult)
async def agent_structure(payload: AgentStructureRequest) -> GenerateResult:
    """Phase 1 — the agent proposes the module ? task structure."""
    from app.domain.agent_estimation import agent_propose_structure

    settings = get_settings()
    model = _validate_model(payload.model)
    client = _require_client()
    try:
        return await agent_propose_structure(
            payload.query,
            client=client,
            model=model,
            reasoning_effort=payload.reasoning_effort or settings.AGENT_REASONING_EFFORT,
            persona=payload.persona,
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — provider failure ? 502, no text leak
        log.error("agent_live_failed", stage="structure", error_type=type(exc).__name__)
        raise HTTPException(status_code=502, detail="Failed to propose the structure.") from exc


@router.post("/agent/hours", response_model=TaskHoursResult)
async def agent_hours(payload: AgentHoursRequest) -> TaskHoursResult:
    """Phase 2 — deterministic per-task hours, then agent recovery on flagged tasks."""
    from app.domain.agent_estimation import agent_estimate_task_hours

    settings = get_settings()
    model = _validate_model(payload.model)
    client = _require_client()
    try:
        return await agent_estimate_task_hours(
            payload.modules,
            client=client,
            model=model,
            reasoning_effort=payload.reasoning_effort or settings.AGENT_REASONING_EFFORT,
            max_iterations=payload.max_iterations or settings.AGENT_MAX_ITERATIONS,
            top_k=payload.search_top_k,
            distance_threshold=payload.search_distance_threshold,
            persona=payload.persona,
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — provider failure ? 502, no text leak
        log.error("agent_live_failed", stage="hours", error_type=type(exc).__name__)
        raise HTTPException(status_code=502, detail="Failed to estimate task hours.") from exc
