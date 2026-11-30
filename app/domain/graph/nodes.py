"""The five graph nodes (Session 13, Level 1) — pure ``state -> partial update``.

Each node reuses the Session 9–13 building blocks rather than re-implementing them:

* ``extract_requirements`` / ``classify_components`` / ``generate_estimate`` go
  through ``LLMWrapper.complete_structured`` (Instructor + LiteLLM) — the same
  structured-output path the RAG reformulator uses.
* ``search_budgets`` reuses the real retrieval via ``make_retrieval_backend``
  (historical-task chunks, the recorded engineer-hours).
* ``validate_and_consolidate`` ports the deterministic guardrails, in hours.

Observability: every node body runs inside ``logfire.span("node: <name>")`` when
Logfire is available (a guarded import, so the module imports without it). Every
node also appends one ``NodeEvent`` to the ``events`` accumulator, so the exported
trace and the UI work without a paid token (spec 027).

Dependency wiring: nodes self-wire through local ``from app.dependencies import …``
imports, so tests monkeypatch those symbols and run the graph network-free.
"""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from typing import Any

import structlog

from app.domain.graph.schemas import (
    ComponentClassification,
    ConsolidatedEstimate,
    RequirementsExtraction,
)
from app.domain.graph.state import BudgetMatch, EstimationState

log = structlog.get_logger(__name__)


def _span(name: str):
    """A Logfire span when Logfire is configured, otherwise a no-op.

    Checking ``observability._configured`` (set by ``configure_logfire``) avoids
    Logfire's "not configured" warning on every node in a unit test, and keeps the
    nodes import-safe without a token.
    """
    try:
        from app.domain.graph import observability

        if not observability._configured:
            return nullcontext()
        import logfire

        return logfire.span(f"node: {name}")
    except Exception:  # noqa: BLE001 — observability must never break a node
        return nullcontext()


def _event(node: str, label: str, message: str) -> dict[str, str]:
    return {"node": node, "label": label, "message": message}


def _is_reasoning_model(model: str) -> bool:
    return model.lower().startswith("gpt-5")


def _max_tokens_for(model: str) -> int:
    """Reasoning models need a generous budget; plain chat models must not get it."""
    return 8000 if _is_reasoning_model(model) else 4000


async def extract_requirements(state: EstimationState) -> dict:
    """Transcript → a flat list of requirements (structured LLM call)."""
    with _span("extract_requirements"):
        from app.config import get_settings
        from app.dependencies import get_llm_wrapper
        from app.prompts.loader import render_graph_system_prompt

        settings = get_settings()
        wrapper = get_llm_wrapper()
        result, _meta = await asyncio.to_thread(
            wrapper.complete_structured,
            system_prompt=render_graph_system_prompt("extract"),
            user_message=state["transcript"],
            response_model=RequirementsExtraction,
            model_override=settings.GRAPH_EXTRACTION_MODEL,
        )
        requirements = [r.strip() for r in result.requirements if r.strip()]
        return {
            "requirements": requirements,
            "events": [_event("extract_requirements", "requirements", f"{len(requirements)} requirements")],
        }


async def classify_components(state: EstimationState) -> dict:
    """Requirements → components with a category (structured LLM call)."""
    with _span("classify_components"):
        from app.config import get_settings
        from app.dependencies import get_llm_wrapper
        from app.prompts.loader import render_graph_system_prompt

        settings = get_settings()
        wrapper = get_llm_wrapper()
        requirements = state.get("requirements") or []
        user_message = "Requirements:\n" + "\n".join(f"- {r}" for r in requirements)
        result, _meta = await asyncio.to_thread(
            wrapper.complete_structured,
            system_prompt=render_graph_system_prompt("classify"),
            user_message=user_message,
            response_model=ComponentClassification,
            model_override=settings.GRAPH_EXTRACTION_MODEL,
        )
        components = [
            {"name": c.name.strip(), "category": c.category.strip()}
            for c in result.components
            if c.name.strip()
        ]
        return {
            "components": components,
            "events": [_event("classify_components", "components", f"{len(components)} components")],
        }


async def search_budgets(state: EstimationState) -> dict:
    """For each component, retrieve reference tasks (SEQUENTIAL for now).

    Returns only the NEW matches; the ``operator.add`` reducer grows the list. A
    per-component retrieval failure is soft: it appends to ``errors`` and the node
    continues.
    """
    with _span("search_budgets"):
        from app.config import get_settings
        from app.generation.rag.agent_retrieval import make_retrieval_backend

        settings = get_settings()
        backend = make_retrieval_backend(
            top_k=settings.TASK_HOURS_TOP_K,
            distance_threshold=settings.TASK_HOURS_DISTANCE_THRESHOLD,
        )
        components = state.get("components") or []
        matches: list[BudgetMatch] = []
        errors: list[str] = []
        for component in components:
            query = f"{component['name']} ({component['category']})"
            try:
                items = await backend(query, None)
            except Exception as exc:  # noqa: BLE001 — soft-fail one component
                log.warning("graph_node_search_budgets_error", component=component["name"], error=str(exc)[:200])
                errors.append(f"search_budgets failed for {component['name']!r}: {exc}")
                continue
            for item in items:
                hours = item.get("estimated_hours")
                if hours is None:
                    continue
                matches.append(
                    {
                        "component": component["name"],
                        "reference_budget_id": item.get("budget_id"),
                        "amount": float(hours),
                        "distance": float(item.get("distance", 0.0)),
                    }
                )
        update: dict = {
            "budget_matches": matches,
            "events": [_event("search_budgets", "budget_matches", f"{len(matches)} matches over {len(components)} components")],
        }
        if errors:
            update["errors"] = errors
        return update


def _norm(name: str) -> str:
    """Normalise a component name for reference lookup (strip a trailing ``[...]``)."""
    base = name.split("[", 1)[0]
    return base.strip().lower()


def _references_for(component: str, matches: list[BudgetMatch]) -> list[float]:
    """The historical reference hours retrieved for one component (name-normalised)."""
    target = _norm(component)
    return [m["amount"] for m in matches if _norm(m["component"]) == target]


async def generate_estimate(state: EstimationState) -> dict:
    """Consolidate components + their budget matches into a structured estimate."""
    with _span("generate_estimate"):
        from app.config import get_settings
        from app.dependencies import get_llm_wrapper
        from app.prompts.loader import render_graph_system_prompt

        settings = get_settings()
        wrapper = get_llm_wrapper()
        components = state.get("components") or []
        matches = state.get("budget_matches") or []

        lines: list[str] = []
        for component in components:
            refs = _references_for(component["name"], matches)
            ref_text = ", ".join(f"{h:.0f}h" for h in refs) if refs else "no references"
            lines.append(f"- {component['name']} [{component['category']}]: references = {ref_text}")
        user_message = "Components and their historical reference hours:\n" + "\n".join(lines)

        model = settings.GRAPH_GENERATION_MODEL
        result, _meta = await asyncio.to_thread(
            wrapper.complete_structured,
            system_prompt=render_graph_system_prompt("estimate"),
            user_message=user_message,
            response_model=ConsolidatedEstimate,
            model_override=model,
            max_tokens=_max_tokens_for(model),
        )
        return {
            "estimate": result.model_dump(),
            "events": [
                _event(
                    "generate_estimate",
                    "estimate",
                    f"{len(result.components)} components, total {result.total_hours}h",
                )
            ],
        }


def _validate(estimate: dict, matches: list[BudgetMatch]) -> list[str]:
    """Deterministic guardrails over an hours estimate; empty list == clean."""
    issues: list[str] = []
    components = estimate.get("components") or []
    component_sum = 0.0
    for component in components:
        name = component.get("name", "?")
        hours = component.get("estimated_hours")
        refs = _references_for(name, matches)
        if hours is None:
            if not refs:
                issues.append(f"{name!r} has no historical reference (unbudgeted).")
            else:
                issues.append(f"{name!r} was left without hours despite having references.")
            continue
        component_sum += hours
        if not refs:
            issues.append(f"{name!r} has no historical reference (unbudgeted).")
            continue
        low = min(refs) * 0.5
        high = max(refs) * 2.0
        if not (low <= hours <= high):
            issues.append(
                f"{name!r} estimate {hours}h is outside the plausible range "
                f"[{round(low, 1)}, {round(high, 1)}]h implied by its references."
            )

    total = estimate.get("total_hours")
    if total is None:
        issues.append("Total hours is missing.")
    else:
        if total <= 0:
            issues.append("Total hours is non-positive.")
        if abs(component_sum - total) > 0.5:
            issues.append(
                f"Total {total}h does not match the sum of components ({round(component_sum, 1)}h)."
            )
    return issues


async def validate_and_consolidate(state: EstimationState) -> dict:
    """Run guardrails over the estimate and fix the output ``status``."""
    with _span("validate_and_consolidate"):
        estimate = state.get("estimate") or {}
        matches = state.get("budget_matches") or []
        issues = _validate(estimate, matches)
        status = "validated" if not issues else "needs_review"
        update: dict = {
            "status": status,
            "events": [_event("validate_and_consolidate", "status", f"{status} ({len(issues)} issues)")],
        }
        if issues:
            update["errors"] = issues
        log.info("graph_node_validate", status=status, issues=len(issues))
        return update
