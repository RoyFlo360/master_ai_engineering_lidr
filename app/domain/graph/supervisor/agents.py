"""The four specialist agents — pure ``state -> partial update`` (spec 030, Level 1).

Each agent holds at most ONE tool, and the tools are the Session-12 ones: nothing new is
created, they are distributed (``privilege.AGENT_PRIVILEGES``). The requirements
extractor holds none at all.

Every agent reuses the Session-13 building blocks rather than re-implementing them:

* the structured prompts are ``graph/v1/{extract,classify,estimate}.j2``, rendered by
  ``render_graph_system_prompt`` — one template change serves both graphs;
* the guardrails are ``nodes._validate`` (the same three issue classes the pre-work graph
  and the live gate use);
* retrieval is ``agent_retrieval.make_retrieval_backend`` over ``historical_task``
  chunks, so the supervisor grounds on the same corpus as every other flow.

Hours, not engineer-days: the whole repo says hours, and no conversion constant exists
here on purpose.
"""

from __future__ import annotations

import asyncio
import json
from time import perf_counter

import structlog

from app.config import get_settings
from app.domain.graph.nodes import (
    _max_tokens_for,
    _norm,
    _references_for,
    _validate,
)
from app.domain.graph.schemas import (
    ComponentClassification,
    ConsolidatedEstimate,
    RequirementsExtraction,
)
from app.domain.graph.supervisor.privilege import (
    CALCULATE_TOOL,
    guarded_dispatch,
    record_model_action,
)
from app.domain.graph.supervisor.state import SupervisorState
from app.generation.rag.agent_retrieval import make_args_backend
from app.prompts.loader import render_graph_system_prompt

log = structlog.get_logger()


def _step_of(state: SupervisorState) -> int:
    """The supervisor step that dispatched this agent (the audit trail's x-axis)."""
    return int(state.get("supervisor_steps") or 0)


def _wrapper():
    """The LLM wrapper — imported here so a test can patch the dependency factory."""
    from app.dependencies import get_llm_wrapper

    return get_llm_wrapper()


# --------------------------------------------------------------------------- #
# requirements_extractor — NO business tools                                  #
# --------------------------------------------------------------------------- #
async def requirements_extractor(state: SupervisorState) -> dict:
    """Transcript → requirements → components. TWO structured calls, ZERO tools.

    Absorbs the pre-work ``extract_requirements`` and ``classify_components``: both are
    pure reasoning over text with no retrieval, so splitting them across two agents
    would buy coordination overhead and nothing else.

    Minimum privilege is structural here, not a promise: this function never reaches the
    guarded dispatcher, and ``AGENT_PRIVILEGES["requirements_extractor"]`` is the empty
    set — any tool it tried would be denied before executing.
    """
    settings = get_settings()
    step = _step_of(state)
    estimation_id = state.get("estimation_id")
    model = settings.GRAPH_EXTRACTION_MODEL

    started = perf_counter()
    extraction, _meta = await asyncio.to_thread(
        _wrapper().complete_structured,
        system_prompt=render_graph_system_prompt("extract"),
        user_message=state.get("transcript") or "",
        response_model=RequirementsExtraction,
        model_override=model,
    )
    requirements = [r.strip() for r in extraction.requirements if r.strip()]
    contribution_extract = record_model_action(
        "requirements_extractor",
        "extract_requirements",
        step=step,
        estimation_id=estimation_id,
        model=model,
        summary=f"{len(requirements)} requirements extracted",
        duration_ms=int((perf_counter() - started) * 1000),
    )

    started = perf_counter()
    classification, _meta = await asyncio.to_thread(
        _wrapper().complete_structured,
        system_prompt=render_graph_system_prompt("classify"),
        user_message="Requirements:\n" + "\n".join(f"- {r}" for r in requirements),
        response_model=ComponentClassification,
        model_override=model,
    )
    components = [
        {"name": c.name.strip(), "category": c.category.strip()}
        for c in classification.components
        if c.name.strip()
    ]
    contribution_classify = record_model_action(
        "requirements_extractor",
        "classify_components",
        step=step,
        estimation_id=estimation_id,
        model=model,
        summary=f"{len(components)} components: " + ", ".join(c["name"] for c in components[:5]),
        duration_ms=int((perf_counter() - started) * 1000),
    )

    log.info(
        "supervisor_agent_requirements_extractor",
        requirements=len(requirements),
        components=len(components),
    )
    return {
        "requirements": requirements,
        "components": components,
        "agent_contributions": [contribution_extract, contribution_classify],
    }


# --------------------------------------------------------------------------- #
# budget_searcher — search_budgets only                                       #
# --------------------------------------------------------------------------- #
async def budget_searcher(state: SupervisorState) -> dict:
    """For each component, retrieve historical reference hours.

    Retrieval goes through the guarded dispatcher, so each search is privilege-checked,
    argument-validated (``SearchBudgetsArgs``) and audited.

    A per-component failure stays SOFT: it appends to ``errors`` and the loop carries
    on. One unreachable component must not lose the other components' references.
    """
    settings = get_settings()
    step = _step_of(state)
    estimation_id = state.get("estimation_id")
    # ``dispatch_tool`` calls ``backend(args)``; the two-arg factory is adapted here so a
    # one-argument call cannot silently fall into a TypeError -> soft error -> zero matches.
    backend = make_args_backend(
        settings.AGENT_SEARCH_TOP_K, settings.AGENT_SEARCH_DISTANCE_THRESHOLD
    )

    matches: list[dict] = []
    contributions: list[dict] = []
    errors: list[str] = []

    for component in state.get("components") or []:
        result, contribution = await guarded_dispatch(
            "budget_searcher",
            "search_budgets",
            {
                "query": f"{component['name']} ({component['category']})",
                "filters": {
                    "sectors": None,
                    "component_type": component["category"],
                    "year_min": None,
                    "year_max": None,
                },
            },
            step=step,
            estimation_id=estimation_id,
            backend=backend,
        )
        contributions.append(contribution)

        if not result.get("ok", True) and result.get("error"):
            errors.append(
                f"budget search failed for {component['name']!r}: {result.get('summary')}"
            )
            continue

        for item in result.get("items") or []:
            hours = item.get("estimated_hours")
            if hours is None:
                continue
            matches.append(
                {
                    "component": component["name"],
                    "reference_budget_id": item.get("budget_id"),
                    "amount": float(hours),
                    "distance": float(item.get("distance") or 0.0),
                }
            )

    log.info(
        "supervisor_agent_budget_searcher",
        components=len(state.get("components") or []),
        matches=len(matches),
    )
    update: dict = {"budget_matches": matches, "agent_contributions": contributions}
    if errors:
        update["errors"] = errors
    return update


# --------------------------------------------------------------------------- #
# estimate_generator — the arithmetic tool + consolidation                    #
# --------------------------------------------------------------------------- #
def _reference_rows_for(component: str, matches: list[dict]) -> list[float]:
    """Every reference amount belonging to ``component`` (name-normalised)."""
    return _references_for(component, matches)


async def estimate_generator(state: SupervisorState) -> dict:
    """Anchor each component with the tool, then consolidate with the model.

    Two phases, which is the honest reading of "the calculate tool":

    1. **Arithmetic (``calculate_estimate``).** Deterministic: for each component the
       median of its historical reference hours plus a fixed contingency. No LLM, so it
       is reproducible — and it is what makes the estimate *grounded* rather than
       model-invented.
    2. **Consolidation (the model).** The anchors go into the prompt alongside the raw
       references, so the model rounds and reconciles rather than picking numbers.
    """
    settings = get_settings()
    step = _step_of(state)
    estimation_id = state.get("estimation_id")
    components = state.get("components") or []
    matches = state.get("budget_matches") or []

    # --- phase 1: deterministic anchoring, under privilege ----------------- #
    anchors: list[dict] = []
    contributions: list[dict] = []
    for component in components:
        refs = _reference_rows_for(component["name"], matches)
        if not refs:
            anchors.append({"name": component["name"], "has_match": False})
            continue
        result, contribution = await guarded_dispatch(
            "estimate_generator",
            CALCULATE_TOOL,
            {"components": [{"name": component["name"], "reference_amounts": list(refs)}]},
            step=step,
            estimation_id=estimation_id,
        )
        contributions.append(contribution)
        rows = (result.get("components") or [{}])[0]
        anchors.append(
            {
                "name": component["name"],
                "estimated_hours": rows.get("estimated_hours"),
                "unbudgeted": bool(rows.get("unbudgeted", False)),
                "has_match": bool(result.get("ok", True)) and not rows.get("unbudgeted", False),
            }
        )

    # --- phase 2: consolidation -------------------------------------------- #
    anchor_by_name = {a["name"]: a for a in anchors}
    lines: list[str] = []
    for component in components:
        refs = _reference_rows_for(component["name"], matches)
        ref_text = ", ".join(f"{h:.0f}h" for h in refs) if refs else "no references"
        anchor = anchor_by_name.get(component["name"]) or {}
        if anchor.get("has_match"):
            anchor_text = f" | anchor = {anchor['estimated_hours']}h"
        else:
            anchor_text = " | no anchor (no historical analog)"
        lines.append(
            f"- {component['name']} [{component['category']}]: references = {ref_text}{anchor_text}"
        )

    model = settings.GRAPH_GENERATION_MODEL
    started = perf_counter()
    result, _meta = await asyncio.to_thread(
        _wrapper().complete_structured,
        system_prompt=render_graph_system_prompt("estimate"),
        user_message="Components, their historical reference hours and the deterministic "
        "anchors:\n" + "\n".join(lines),
        response_model=ConsolidatedEstimate,
        model_override=model,
        max_tokens=_max_tokens_for(model),
    )
    contributions.append(
        record_model_action(
            "estimate_generator",
            "consolidate_estimate",
            step=step,
            estimation_id=estimation_id,
            model=model,
            summary=f"total {result.total_hours}h over {len(result.components)} components "
            f"(confidence {result.confidence})",
            duration_ms=int((perf_counter() - started) * 1000),
        )
    )

    log.info(
        "supervisor_agent_estimate_generator",
        components=len(result.components),
        total_hours=result.total_hours,
        anchored=sum(1 for a in anchors if a.get("has_match")),
    )
    return {
        "estimate": result.model_dump(),
        "component_anchors": anchors,
        "agent_contributions": contributions,
    }


# --------------------------------------------------------------------------- #
# coherence_validator — validate_estimate only                                #
# --------------------------------------------------------------------------- #
def _confidence_score(estimate: dict, issues: list[str], grounded: int, total: int) -> float:
    """Map the model's label × grounding × guardrail issues onto a 0..1 signal.

    Deterministic ON PURPOSE. The human-review trigger has to be reproducible and
    unit-testable, so the model's self-reported ``"high"`` cannot on its own carry an
    ungrounded estimate past the gate — it is only the starting point, scaled by how much
    of the estimate actually has historical precedent and penalised per guardrail issue.
    """
    base = {"low": 0.3, "medium": 0.6, "high": 0.9}.get(estimate.get("confidence"), 0.6)
    ratio = (grounded / total) if total else 0.0
    return max(0.0, min(1.0, round(base * ratio - 0.1 * len(issues), 3)))


def _is_out_of_range(issues: list[str]) -> bool:
    """Whether any guardrail issue is a range violation.

    The phrase the check matches mirrors ``nodes._validate`` and is pinned by a test —
    changing that sentence without changing this would silently disable trigger 2.
    """
    return any("outside the plausible range" in issue for issue in issues)


async def coherence_validator(state: SupervisorState) -> dict:
    """Run the guardrails over the estimate and publish the FACTS the gate reads.

    This agent writes facts (``confidence``, ``out_of_range``, ``grounded_components``)
    and never the verdict. The gate owns the verdict — that split is what lets the
    threshold move via configuration without touching the validator.
    """
    step = _step_of(state)
    estimation_id = state.get("estimation_id")
    estimate = state.get("estimate") or {}
    matches = state.get("budget_matches") or []
    components = estimate.get("components") or []

    result, contribution = await guarded_dispatch(
        "coherence_validator",
        "validate_estimate",
        {
            "components": [
                {
                    "name": c.get("name", "?"),
                    "estimated_hours": c.get("estimated_hours") or 0,
                    "reference_amounts": _reference_rows_for(c.get("name", "?"), matches),
                }
                for c in components
            ],
            "total_hours": estimate.get("total_hours") or 0,
        },
        step=step,
        estimation_id=estimation_id,
    )

    # The deterministic range/sum guardrails, reused verbatim from the pre-work node so
    # the two paths cannot drift apart.
    issues = _validate(estimate, matches)
    grounded = sum(1 for c in components if _reference_rows_for(c.get("name", "?"), matches))
    total = len(components)
    confidence = _confidence_score(estimate, issues, grounded, total)

    log.info(
        "supervisor_agent_coherence_validator",
        issues=len(issues),
        confidence=confidence,
        grounded=grounded,
        total=total,
    )
    update: dict = {
        "status": "validated" if not issues else "needs_review",
        "validation": result,
        "confidence": confidence,
        "out_of_range": _is_out_of_range(issues),
        "grounded_components": grounded,
        "agent_contributions": [contribution],
    }
    if issues:
        update["errors"] = issues
    return update


async def render_decision_digest(state: SupervisorState) -> str:  # pragma: no cover
    """Kept for symmetry with the router; the digest lives in ``supervisor.py``."""
    return json.dumps({"components": len(state.get("components") or [])})
