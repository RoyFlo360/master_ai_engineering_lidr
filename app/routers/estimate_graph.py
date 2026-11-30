"""``POST /v1/estimate/graph`` — the estimation flow as a LangGraph run (S13).

Same external contract as the other estimate endpoints (transcript in, structured
estimate + ``status`` out); underneath, it drives the compiled ``StateGraph`` built
at startup (``app.state.graph``) with the request's ``estimation_id`` as the
checkpointer ``thread_id``, so the run is persisted (Postgres) or at least coherent
(MemorySaver) per request.

Thin transport: validation in the request schema (422), graph/LLM failures → 502
with a generic body, and a graph that could not be built at startup
(``app.state.graph is None``) → 503. No auth, consistent with the rest of this
repository.
"""

from __future__ import annotations

import time
from uuid import uuid4

import structlog
from fastapi import APIRouter, HTTPException, Request

from app.domain.graph.artifacts import to_mermaid, trace_records
from app.domain.schemas.graph_estimation import (
    GraphEstimateRequest,
    GraphEstimateResponse,
)

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1/estimate", tags=["estimate-graph"])


@router.post("/graph", response_model=GraphEstimateResponse)
async def estimate_graph(request: Request, payload: GraphEstimateRequest) -> GraphEstimateResponse:
    """Run the estimation graph over a transcript and return estimate + status."""
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Estimation graph is not available.")

    checkpointer_kind = getattr(request.app.state, "graph_checkpointer", "unknown")
    estimation_id = payload.estimation_id or str(uuid4())
    config = {"configurable": {"thread_id": estimation_id}}
    started = time.perf_counter()
    try:
        result = await graph.ainvoke(
            {"transcript": payload.transcript, "estimation_id": estimation_id},
            config,
        )
    except Exception as exc:  # noqa: BLE001 — any node/LLM failure → 502, no text leak
        log.error(
            "graph_estimate_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to produce an estimate.") from exc

    duration_ms = int(max(0.0, (time.perf_counter() - started) * 1000))
    return GraphEstimateResponse(
        estimation_id=estimation_id,
        checkpointer=checkpointer_kind,
        status=result.get("status") or "needs_review",
        estimate=result.get("estimate"),
        requirements=result.get("requirements") or [],
        components=result.get("components") or [],
        budget_matches=result.get("budget_matches") or [],
        errors=result.get("errors") or [],
        node_events=trace_records(result),
        graph_mermaid=to_mermaid(),
        duration_ms=duration_ms,
    )
