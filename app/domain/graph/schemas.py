"""Node-internal LLM I/O models for the graph (Session 13).

These are the ``response_model``s the structured-output nodes hand to
``LLMWrapper.complete_structured`` (Instructor validates and re-prompts the LLM
against them). They are deliberately kept out of ``app.domain.schemas`` — that
package is the external contract with the client; these are the graph nodes'
private plumbing.

Hours, not engineer-days: the product contract is hours
(``GroundedEstimate.total_hours``), and the historical corpus records hours, so the
graph never introduces a second unit or an 8-hour conversion constant.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Confidence = Literal["low", "medium", "high"]


class RequirementsExtraction(BaseModel):
    """Output of ``extract_requirements``: the flat list of requirements."""

    requirements: list[str] = Field(
        default_factory=list,
        description="Concrete, atomic functional/technical requirements the client "
        "wants, one per item, in concise English. Ignore small talk.",
    )


class ComponentModel(BaseModel):
    """One classified component (mirrors the ``Component`` TypedDict)."""

    name: str = Field(description="Short component name, e.g. 'Business backend API'.")
    category: str = Field(
        description="Coarse category, e.g. 'backend', 'integration', 'mobile', "
        "'analytics', 'frontend', 'infrastructure'."
    )


class ComponentClassification(BaseModel):
    """Output of ``classify_components``: requirements grouped into components."""

    components: list[ComponentModel] = Field(default_factory=list)


class ComponentEstimate(BaseModel):
    """A single component's consolidated effort in the final estimate."""

    name: str
    estimated_hours: int | None = Field(
        default=None,
        ge=0,
        description="Consolidated effort in engineer-HOURS, as an INTEGER in THIS "
        "field. Set it to the rounded median of the component's references. Use "
        "null ONLY when the component has NO references.",
    )
    rationale: str = Field(
        description="One line on how the number was derived from the references."
    )


class ConsolidatedEstimate(BaseModel):
    """Output of ``generate_estimate``: the structured estimate.

    Grounded in the ``budget_matches`` the graph accumulated (historical hours), so
    the numbers trace back to retrieved references rather than being invented.
    """

    components: list[ComponentEstimate] = Field(default_factory=list)
    total_hours: int | None = Field(default=None, ge=0)
    confidence: Confidence = "medium"
    reasoning: str = Field(description="Short explanation of the consolidation.")
