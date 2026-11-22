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

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

Confidence = Literal["low", "medium", "high"]

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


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
# Trace models                                                                #
# --------------------------------------------------------------------------- #
class AgentStep(BaseModel):
    """One reason→act→observe step of the loop."""

    step: int = Field(ge=1)
    reasoning_summary: str | None = None
    tool: str = Field(description="Name of the invoked tool.")
    tool_args: dict[str, Any] = Field(description="Arguments the model passed.")
    observation: str = Field(description="Human-readable summary of the result.")


class AgentTrace(BaseModel):
    """The ordered record of everything the agent did."""

    steps: list[AgentStep] = Field(default_factory=list)

    def render(self) -> str:
        """Render the ``STEP N`` console format from the statement."""
        if not self.steps:
            return "(no tool steps — the agent answered without calling any tool)"
        blocks: list[str] = []
        for step in self.steps:
            reasoning = step.reasoning_summary or "(no reasoning summary emitted)"
            args = _CONTROL_CHARS.sub(
                "", json.dumps(step.tool_args, ensure_ascii=False, default=str)
            )
            blocks.append(
                f"STEP {step.step}\n"
                f"  reasoning:   {reasoning}\n"
                f"  action:      {step.tool}({args})\n"
                f"  observation: {step.observation}"
            )
        return "\n\n".join(blocks)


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
