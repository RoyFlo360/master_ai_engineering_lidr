"""Schemas for the hand-written estimation agent (Session 12).

Three families:

* **Tool arguments** — the loop validates every ``json.loads(call.arguments)``
  into one of these *before* dispatch, so a hallucinated argument becomes an error
  string the model can correct, never an exception that kills the loop.
* **Trace** — ``AgentStep`` / ``AgentTrace``, the reason→act→observe record, and
  ``render`` printing the ``STEP N`` format the exercise asks for.
* **Result** — ``AgentEstimate`` is deliberately LIGHT and distinct from the heavy
  ``GroundedEstimate`` (which mandates per-line citations). The agent's final parse
  fills ``AgentEstimate``; forcing the citation contract on it would turn a
  successful loop into a schema retry storm.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# The trace is a shared contract (Session 12 live): it lives in
# ``app.domain.schemas.agent_trace`` so ``rag`` response schemas can carry it
# without importing this sibling. Re-exported here so ``agent_schemas.AgentTrace``
# keeps working for the loop, the route and the existing tests.
from app.domain.schemas.agent_trace import AgentStep, AgentTrace  # noqa: F401

Confidence = Literal["low", "medium", "high"]



# --------------------------------------------------------------------------- #
# Tool argument models                                                        #
# --------------------------------------------------------------------------- #
class SearchBudgetsFilters(BaseModel):
    """Optional structural filters for one budget search.

    ``sectors`` and the year window are post-filters applied by the adapter;
    ``component_type`` is a free-text query hint only — nothing filters on it, and
    the tool description says so rather than promising a filter that does nothing.
    """

    sectors: list[str] | None = Field(
        default=None, description="Restrict to these client sectors, e.g. ['logistics']."
    )
    component_type: str | None = Field(
        default=None, description="Free-text hint about the kind of component."
    )
    year_min: int | None = Field(default=None, description="Earliest project year.")
    year_max: int | None = Field(default=None, description="Latest project year.")


class SearchBudgetsArgs(BaseModel):
    """Validated arguments for ``search_budgets``."""

    query: str = Field(min_length=1, description="One component, not the whole project.")
    filters: SearchBudgetsFilters | None = None


class ComponentInput(BaseModel):
    """One component to cost, with its historical reference amounts."""

    name: str = Field(min_length=1)
    reference_amounts: list[float] = Field(
        description="Historical hours for analogous work, from search_budgets."
    )


class CalculateEstimateArgs(BaseModel):
    """Validated arguments for ``calculate_estimate``."""

    components: list[ComponentInput]


class ValidateComponentInput(BaseModel):
    """One line to validate."""

    name: str = Field(min_length=1)
    estimated_hours: float
    reference_amounts: list[float] = Field(default_factory=list)


class ValidateEstimateArgs(BaseModel):
    """Validated arguments for ``validate_estimate``."""

    components: list[ValidateComponentInput]
    total_hours: float


# --------------------------------------------------------------------------- #
# Trace models — re-exported from app.domain.schemas.agent_trace              #
# --------------------------------------------------------------------------- #
# (AgentStep / AgentTrace are imported at module top; nothing to redefine here.)


# --------------------------------------------------------------------------- #
# Result models                                                               #
# --------------------------------------------------------------------------- #
class AgentComponent(BaseModel):
    """One costed component in the final estimate."""

    name: str
    estimated_hours: float = Field(ge=0)
    cited_chunk_ids: list[int] = Field(default_factory=list)
    rationale: str = Field(description="Why this number, in one or two sentences.")


class AgentEstimate(BaseModel):
    """The agent's final structured estimate (light — no mandatory citations)."""

    components: list[AgentComponent]
    total_hours: float = Field(ge=0)
    assumptions: list[str] = Field(default_factory=list)
    confidence: Confidence


class AgentUsage(BaseModel):
    """Tokens and cost for one agent run, priced through the wrapper's table."""

    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)


class AgentRunResult(BaseModel):
    """Everything a single agent run produces."""

    estimate: AgentEstimate | None = Field(
        default=None,
        description="None when the loop stopped before producing a parseable estimate.",
    )
    trace: AgentTrace
    iterations: int = Field(ge=0)
    stopped_reason: Literal[
        "completed", "max_iterations", "no_final_estimate", "out_of_scope"
    ] = "completed"
    usage: AgentUsage | None = None
    #: Set when the run produced no estimate and the caller deserves a reason: a
    #: transcript outside the software scope, or components the corpus cannot price.
    message: str | None = None


# --------------------------------------------------------------------------- #
# Session 13 — the two-phase agent (structure + hours recovery).              #
# --------------------------------------------------------------------------- #
class AgentTaskNode(BaseModel):
    """One task the structure agent proposes (no hours)."""

    name: str = Field(min_length=1)
    description: str | None = None


class AgentModuleNode(BaseModel):
    """One module the structure agent proposes, with its tasks."""

    name: str = Field(min_length=1)
    description: str | None = None
    tasks: list[AgentTaskNode] = Field(default_factory=list)


class AgentStructure(BaseModel):
    """The structure agent's output: a module -> task tree, no hours, no sources."""

    modules: list[AgentModuleNode] = Field(default_factory=list)
    confidence: Confidence = "medium"
    reasoning: str = ""


class AgentTaskRef(BaseModel):
    """One flagged task handed to the hours-recovery agent, with the reason."""

    module: str = Field(min_length=1)
    task: str = Field(min_length=1)
    description: str | None = None
    reason: str = Field(description="Why the deterministic pass flagged this task.")


class DeriveTaskHoursNeighbor(BaseModel):
    """One historical analogue, copied verbatim from a ``search_budgets`` item."""

    estimated_hours: int = Field(ge=0)
    distance: float = Field(ge=0.0)
    source_id: int | None = None
    budget_id: str | None = None


class DeriveTaskHoursArgs(BaseModel):
    """Validated arguments for ``derive_task_hours``."""

    module: str = Field(min_length=1)
    task: str = Field(min_length=1)
    neighbors: list[DeriveTaskHoursNeighbor] = Field(
        description="Historical analogues whose hours anchor this task."
    )


class AgentTaskDerivation(BaseModel):
    """The hours the recovery agent derived for one flagged task."""

    module: str
    task: str
    has_match: bool
    estimated_hours: int | None = None
    reliability: float | None = Field(default=None, ge=0.0, le=1.0)


class AgentTaskHoursRun(BaseModel):
    """Everything a hours-recovery run produces."""

    derivations: list[AgentTaskDerivation] = Field(default_factory=list)
    trace: AgentTrace
    iterations: int = Field(ge=0)
    stopped_reason: Literal["completed", "max_iterations"] = "completed"
