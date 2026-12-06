"""``/v1/estimate/graph/live`` — the Session-13 live multi-agent flow (Track L).

Three blocking verbs over one ``thread_id`` plus the streaming/proposal extras:

* ``POST /v1/estimate/graph/live`` — START. Runs to the first human gate.
* ``POST .../{id}/resume`` — RESUME with the human's decision; 409 when nothing is
  pending.
* ``GET  .../{id}/state`` — read the snapshot; 404 for an unknown id.
* ``POST .../stream`` / ``.../{id}/resume-stream`` — 202, run in the background.
* ``GET  .../{id}/progress`` — the run state plus the per-agent activity feed.
* ``POST .../{id}/proposal`` — draft a proposal over the validated estimate; 409 if
  there is none.

This router is ADDITIVE. ``POST /v1/estimate/graph`` keeps returning the pre-work
contract (``checkpointer``, ``node_events``, ``graph_mermaid``), so the fifth Streamlit
tab is untouched. The live flow namespaces its thread ids (``s13l:``) so the two
states can never collide on one thread.

No auth, consistent with the rest of this repository. Graph/LLM failures → 502 with a
generic body; a graph that failed to build at startup → 503.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from langgraph.types import Command

from app.dependencies import get_graph_activity
from app.domain.graph.activity import GraphActivityLog, describe_node
from app.domain.graph.live_state import build_run_state, progress_state
from app.domain.graph.personas import persona_for
from app.domain.schemas.graph_estimation import (
    ActivityEntry,
    GraphEstimateRequest,
    GraphProgress,
    GraphProposalResponse,
    GraphResumeRequest,
    GraphRunState,
)

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1/estimate", tags=["estimate-graph-live"])

#: Both graphs share one checkpointer, so the live flow namespaces its thread ids.
_THREAD_PREFIX = "s13l"


def _thread_config(estimation_id: str) -> dict:
    return {"configurable": {"thread_id": f"{_THREAD_PREFIX}:{estimation_id}"}}


def _require_graph(request: Request):
    graph = getattr(request.app.state, "live_graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Live estimation graph is not available.")
    return graph


@router.post("/graph/live", response_model=GraphRunState)
async def start_live_graph(request: Request, payload: GraphEstimateRequest) -> GraphRunState:
    """START the live flow; runs to the first human gate or to completion."""
    graph = _require_graph(request)
    estimation_id = payload.estimation_id or str(uuid4())
    config = _thread_config(estimation_id)
    try:
        await graph.ainvoke(
            {"transcript": payload.transcript, "estimation_id": estimation_id}, config
        )
        snapshot = await graph.aget_state(config)
    except Exception as exc:  # noqa: BLE001 — any node/LLM failure is a 502.
        log.error("live_graph_start_failed", estimation_id=estimation_id, error=str(exc)[:300])
        raise HTTPException(status_code=502, detail="Failed to produce an estimate.") from exc
    return build_run_state(estimation_id, snapshot)


@router.post("/graph/live/{estimation_id}/resume", response_model=GraphRunState)
async def resume_live_graph(
    request: Request, estimation_id: str, payload: GraphResumeRequest
) -> GraphRunState:
    """RESUME a paused run with the human's decision."""
    graph = _require_graph(request)
    config = _thread_config(estimation_id)
    snapshot = await graph.aget_state(config)
    if not getattr(snapshot, "next", None):
        raise HTTPException(
            status_code=409,
            detail="No pending human gate for this estimation_id (already completed or unknown).",
        )
    try:
        await graph.ainvoke(Command(resume=payload.decision), config)
        snapshot = await graph.aget_state(config)
    except Exception as exc:  # noqa: BLE001
        log.error("live_graph_resume_failed", estimation_id=estimation_id, error=str(exc)[:300])
        raise HTTPException(status_code=502, detail="Failed to resume the estimate.") from exc
    return build_run_state(estimation_id, snapshot)


@router.get("/graph/live/{estimation_id}/state", response_model=GraphRunState)
async def live_graph_state(request: Request, estimation_id: str) -> GraphRunState:
    """Read a run's current snapshot (pending gate + artifacts)."""
    graph = _require_graph(request)
    snapshot = await graph.aget_state(_thread_config(estimation_id))
    if not getattr(snapshot, "created_at", None) and not (getattr(snapshot, "values", None) or {}):
        raise HTTPException(status_code=404, detail="Unknown estimation_id.")
    return build_run_state(estimation_id, snapshot)


# --------------------------------------------------------------------------- #
# Streaming: drive the graph in the background and fill the activity feed.     #
# --------------------------------------------------------------------------- #
async def _stream_graph(
    *, graph, activity: GraphActivityLog, payload, config: dict, estimation_id: str
) -> None:
    """BackgroundTask body: ``astream(stream_mode="updates")`` → one line per node."""
    try:
        async for chunk in graph.astream(payload, config, stream_mode="updates"):
            for node_name, update in chunk.items():
                for line in describe_node(node_name, update):
                    activity.append(
                        estimation_id,
                        node=line["node"],
                        label=line["label"],
                        message=line["message"],
                    )
    except Exception as exc:  # noqa: BLE001 — surface the failure in the feed.
        log.error("live_graph_stream_failed", estimation_id=estimation_id, error=str(exc)[:300])
        activity.append(estimation_id, node="error", label="Error", message=str(exc)[:200])


@router.post("/graph/live/stream", response_model=GraphProgress, status_code=202)
async def stream_live_graph(
    request: Request,
    payload: GraphEstimateRequest,
    background: BackgroundTasks,
    activity: GraphActivityLog = Depends(get_graph_activity),
) -> GraphProgress:
    """START in the background; returns 202 immediately, poll ``/progress``."""
    graph = _require_graph(request)
    estimation_id = payload.estimation_id or str(uuid4())
    config = _thread_config(estimation_id)
    activity.reset(estimation_id)
    background.add_task(
        _stream_graph,
        graph=graph,
        activity=activity,
        payload={"transcript": payload.transcript, "estimation_id": estimation_id},
        config=config,
        estimation_id=estimation_id,
    )
    return GraphProgress(estimation_id=estimation_id, state="running", activity=[])


@router.post("/graph/live/{estimation_id}/resume-stream", response_model=GraphProgress, status_code=202)
async def resume_stream_live_graph(
    request: Request,
    estimation_id: str,
    payload: GraphResumeRequest,
    background: BackgroundTasks,
    activity: GraphActivityLog = Depends(get_graph_activity),
) -> GraphProgress:
    """RESUME a paused run in the background; 409 when nothing is pending."""
    graph = _require_graph(request)
    config = _thread_config(estimation_id)
    snapshot = await graph.aget_state(config)
    if not getattr(snapshot, "next", None):
        raise HTTPException(
            status_code=409,
            detail="No pending human gate for this estimation_id (already completed or unknown).",
        )
    background.add_task(
        _stream_graph,
        graph=graph,
        activity=activity,
        payload=Command(resume=payload.decision),
        config=config,
        estimation_id=estimation_id,
    )
    return GraphProgress(estimation_id=estimation_id, state="running", activity=[])


@router.get("/graph/live/{estimation_id}/progress", response_model=GraphProgress)
async def live_graph_progress(
    request: Request,
    estimation_id: str,
    activity: GraphActivityLog = Depends(get_graph_activity),
) -> GraphProgress:
    """Poll a background run: state (running/paused/completed) + the activity feed."""
    graph = _require_graph(request)
    snapshot = await graph.aget_state(_thread_config(estimation_id))
    run = build_run_state(estimation_id, snapshot)
    # No 404 here: right after START the first checkpoint may not exist yet, so report
    # "running" and let the poller keep going until a node commits or the run pauses.
    return GraphProgress(
        **run.model_dump(),
        state=progress_state(snapshot),
        activity=[ActivityEntry(**entry) for entry in activity.read(estimation_id)],
    )


@router.post("/graph/live/{estimation_id}/proposal", response_model=GraphProposalResponse)
async def live_graph_proposal(request: Request, estimation_id: str) -> GraphProposalResponse:
    """Draft a proposal over the run's validated estimate (no graph re-run)."""
    from app.config import get_settings
    from app.domain.graph.agents.proposal import build_proposal

    graph = _require_graph(request)
    snapshot = await graph.aget_state(_thread_config(estimation_id))
    values = getattr(snapshot, "values", None) or {}
    estimate = values.get("estimate")
    if not estimate:
        raise HTTPException(
            status_code=409,
            detail="No validated estimate for this estimation_id (run not far enough / unknown).",
        )
    settings = get_settings()
    persona = persona_for("proposal_agent", enabled=settings.GRAPH_PERSONAS_ENABLED)
    try:
        proposal = await asyncio.to_thread(
            build_proposal, estimate, values.get("analysis_report") or {}, persona=persona
        )
    except Exception as exc:  # noqa: BLE001
        log.error("live_graph_proposal_failed", estimation_id=estimation_id, error=str(exc)[:300])
        raise HTTPException(status_code=502, detail="Failed to draft the proposal.") from exc
    return GraphProposalResponse(
        estimation_id=estimation_id,
        title=proposal.title,
        executive_summary=proposal.executive_summary,
        scope=proposal.scope,
        total_hours=proposal.total_hours,
        body_markdown=proposal.body_markdown,
    )
