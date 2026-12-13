"""``/v1/estimate/supervisor`` — the Session-14 multi-agent flow (spec 030).

Three verbs over one ``thread_id``, the same posture as the Session-13 live router:

* ``POST /v1/estimate/supervisor`` — START. Runs until the estimate is done, or until
  the review gate trips. A tripped gate comes back ``status="awaiting_human_review"``.
* ``POST /v1/estimate/supervisor/{estimation_id}/resume`` — RESUME with the human's
  decision (approve / adjust / reject). 409 when nothing is pending.
* ``GET /v1/estimate/supervisor/{estimation_id}/state`` — read the snapshot, so a UI can
  recover a paused run after any delay.

The contract toward the business backend is unchanged — transcript in, estimate plus
``status`` out. The supervisor, the privilege table and the gate are implementation; the
only thing the client must newly understand is that a run may pause.

No auth, consistent with the rest of this repository. Graph/LLM failures → 502; a graph
that failed to build at startup (``app.state.supervisor_graph is None``) → 503.
"""

from __future__ import annotations

from uuid import uuid4

import structlog
from fastapi import APIRouter, HTTPException, Request
from langgraph.types import Command

from app.domain.graph.supervisor.contract import build_run_state
from app.domain.schemas.supervisor_estimation import (
    SupervisorEstimateRequest,
    SupervisorResumeRequest,
    SupervisorRunState,
)

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1/estimate", tags=["estimate-supervisor"])

#: Both the S13-live and S14 graphs share ONE checkpointer and therefore one
#: ``checkpoints`` table. Without a per-flow namespace, the same estimation_id sent to
#: /graph/live and to /supervisor would interleave two incompatible states on one thread
#: — and LangGraph would happily try to resume a supervisor state into the live topology.
_THREAD_PREFIX = "s14"


def thread_id_for(estimation_id: str) -> str:
    """The ONE place the supervisor's thread id is derived.

    Start and resume must agree on this value or the resume is really a fresh
    ``ainvoke`` and the paused run is orphaned (see
    ``exercises/session-14/failure_modes/interrupt_no_resume.py``). The prefix keeps the
    supervisor's thread off the live graph's ``s13l:`` thread on the one shared
    checkpointer.
    """
    return f"{_THREAD_PREFIX}:{estimation_id}"


def _thread_config(estimation_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id_for(estimation_id)}}


def _require_graph(request: Request):
    graph = getattr(request.app.state, "supervisor_graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Supervisor graph is not available.")
    return graph


@router.post("/supervisor", response_model=SupervisorRunState)
async def estimate_supervisor(
    request: Request, payload: SupervisorEstimateRequest
) -> SupervisorRunState:
    """START a supervisor run; runs to completion or to the human gate."""
    graph = _require_graph(request)
    estimation_id = payload.estimation_id or str(uuid4())
    config = _thread_config(estimation_id)
    try:
        await graph.ainvoke(
            {"transcript": payload.transcript, "estimation_id": estimation_id}, config
        )
        snapshot = await graph.aget_state(config)
    except Exception as exc:  # noqa: BLE001 — any node/LLM failure → 502.
        log.error(
            "supervisor_estimate_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to produce an estimate.") from exc

    return build_run_state(estimation_id, snapshot)


@router.post("/supervisor/{estimation_id}/resume", response_model=SupervisorRunState)
async def resume_supervisor(
    request: Request, estimation_id: str, payload: SupervisorResumeRequest
) -> SupervisorRunState:
    """RESUME a paused run with the reviewer's decision; continues to the end."""
    graph = _require_graph(request)
    config = _thread_config(estimation_id)

    # Only a run that is actually paused can be resumed.
    snapshot = await graph.aget_state(config)
    if not getattr(snapshot, "next", None):
        raise HTTPException(
            status_code=409,
            detail="No pending human review for this estimation_id (already completed or unknown).",
        )

    decision = payload.model_dump()
    try:
        await graph.ainvoke(Command(resume=decision), config)
        snapshot = await graph.aget_state(config)
    except Exception as exc:  # noqa: BLE001 — any node/LLM failure → 502.
        log.error(
            "supervisor_estimate_resume_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to resume the estimate.") from exc

    return build_run_state(estimation_id, snapshot)


@router.get("/supervisor/{estimation_id}/state", response_model=SupervisorRunState)
async def supervisor_state(request: Request, estimation_id: str) -> SupervisorRunState:
    """Read the current snapshot of a run (pending review + artifacts)."""
    graph = _require_graph(request)
    snapshot = await graph.aget_state(_thread_config(estimation_id))
    if not getattr(snapshot, "created_at", None) and not (
        getattr(snapshot, "values", None) or {}
    ):
        raise HTTPException(status_code=404, detail="Unknown estimation_id.")
    return build_run_state(estimation_id, snapshot)
