"""The public contract for the graph estimate endpoint (Session 13).

Mirrors the "transcript in, structured estimate + ``status`` out" contract the
service has always exposed — the LangGraph machinery underneath is invisible to the
client. Kept in ``app/domain/schemas`` (the contract layer), separate from the
node-internal LLM models in ``app/domain/graph/schemas.py``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GraphEstimateRequest(BaseModel):
    """Body of ``POST /v1/estimate/graph``."""

    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(min_length=100, max_length=50_000)
    # Used as the checkpointer ``thread_id`` so a re-run resumes the same thread.
    # Defaults to a fresh UUID in the router when omitted.
    estimation_id: str | None = Field(default=None, max_length=128)


class GraphEstimateResponse(BaseModel):
    """The graph's terminal state, surfaced as the endpoint response.

    ``estimate`` is the consolidated ``ConsolidatedEstimate`` (as a dict) and
    ``status`` is the value the ``validate_and_consolidate`` node set — the two the
    external contract cares about. The rest expose the intermediate artifacts for
    the UI / debugging: the requirements, components, budget matches, the per-node
    ``node_events`` trace, the Mermaid topology and the run duration.
    ``checkpointer`` names which saver ran (``"postgres"`` or ``"memory"``), so a
    non-resumable run is visible, never silent.
    """

    estimation_id: str
    checkpointer: str
    status: str
    estimate: dict | None = None
    requirements: list[str] = Field(default_factory=list)
    components: list = Field(default_factory=list)
    budget_matches: list = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    node_events: list = Field(default_factory=list)
    graph_mermaid: str = ""
    duration_ms: int = Field(ge=0)


# --------------------------------------------------------------------------- #
# Session 13 (live) — the multi-agent run contract                            #
# --------------------------------------------------------------------------- #
class GraphResumeRequest(BaseModel):
    """Payload for ``POST /v1/estimate/graph/live/{id}/resume``.

    ``decision`` is the human's answer to whichever gate the run is paused at; the
    ``pending_gate.gate`` field on the state tells the client which shape to send.

    * ``structure_review`` -> ``{"approved": bool, "modules": [{name, tasks: [...]}]}``
    * ``final_review``     -> ``{"validated": bool, "estimate_overrides": {...},
      "want_proposal": bool}``

    Free-form on purpose: one resume verb serves both gates, and the business backend
    supplies the gate-appropriate decision.
    """

    model_config = ConfigDict(extra="forbid")

    decision: dict = Field(default_factory=dict)


class PendingGate(BaseModel):
    """The human gate a paused run is waiting on (the ``interrupt`` payload)."""

    gate: str
    estimation_id: str
    payload: dict = Field(default_factory=dict)


class GraphRunState(BaseModel):
    """A snapshot of the live run: paused at a gate, or completed.

    Returned by START, RESUME and the read-only STATE endpoint. ``status`` is
    ``awaiting_human_review`` while paused — DERIVED by the router, never stored,
    because the run is genuinely mid-node at that point.
    """

    estimation_id: str
    state: Literal["running", "paused", "completed"]
    pending_gate: PendingGate | None = None
    complexity: str | None = None
    structure: dict | None = None
    approved_modules: list[dict] = Field(default_factory=list)
    task_hours: list[dict] = Field(default_factory=list)
    estimate: dict | None = None
    analysis_report: dict | None = None
    proposal: dict | None = None
    status: str | None = None
    errors: list[str] = Field(default_factory=list)
    #: The graph's own per-node trace (the `events` accumulator). Without it a run
    #: is unauditable over HTTP: the nodes record one entry each, and dropping them
    #: left clients with no trace to save.
    events: list[dict] = Field(default_factory=list)


class ActivityEntry(BaseModel):
    """One didactic line of what an agent just did."""

    seq: int = 0
    node: str
    label: str
    message: str
    ts: str | None = None


class GraphProgress(GraphRunState):
    """``GraphRunState`` plus the activity feed, for the polling UI panel."""

    activity: list[ActivityEntry] = Field(default_factory=list)


class GraphProposalResponse(BaseModel):
    """The commercial proposal drafted over a run's validated estimate."""

    estimation_id: str
    title: str
    executive_summary: str
    scope: list[str] = Field(default_factory=list)
    total_hours: int | None = None
    body_markdown: str