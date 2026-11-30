"""The public contract for the graph estimate endpoint (Session 13).

Mirrors the "transcript in, structured estimate + ``status`` out" contract the
service has always exposed — the LangGraph machinery underneath is invisible to the
client. Kept in ``app/domain/schemas`` (the contract layer), separate from the
node-internal LLM models in ``app/domain/graph/schemas.py``.
"""

from __future__ import annotations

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
