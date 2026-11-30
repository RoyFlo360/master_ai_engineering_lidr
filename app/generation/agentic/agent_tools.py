"""The agent's tools: flat Responses schemas + Python implementations.

Three tools, all ``strict: true`` flat Responses schemas:

* ``search_budgets`` **wraps** our Session-9/10 ``retrieve()``. It does not
  reimplement retrieval; it adapts one component query in and chunk dicts out.
* ``calculate_estimate`` is deterministic arithmetic (median + contingency).
* ``validate_estimate`` is the S4-style guardrail pass over a finished estimate.

The tool descriptions are the only thing the model reads to decide when to use a
tool, so they are written for a reader that never sees this code.
"""

from __future__ import annotations

import statistics
from typing import Any, Awaitable, Callable

import structlog

from app.generation.agentic.agent_schemas import (
    CalculateEstimateArgs,
    SearchBudgetsArgs,
    ValidateEstimateArgs,
)

log = structlog.get_logger(__name__)

#: Flat contingency added to every component's central estimate. A flat, visible
#: number keeps the cost model auditable — no hidden multipliers.
CONTINGENCY_FACTOR = 0.15

CONTENT_PREVIEW_CHARS = 160
MAX_PLAUSIBLE_TOTAL_HOURS = 20_000


SEARCH_BUDGETS_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "search_budgets",
    "description": (
        "Search historical project budgets for work analogous to ONE component, and "
        "return the matching items with their recorded effort in engineer-hours. Call "
        "this once per component you need to cost (e.g. once for the payments backend, "
        "once for the mobile app). Use a focused, component-specific query — not the "
        "whole project. Each returned item has an id, a text preview, its sector, its "
        "project year and its recorded hours; use those hours as the reference_amounts "
        "for calculate_estimate."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Natural-language description of the single component.",
            },
            "filters": {
                "type": ["object", "null"],
                "description": "Optional structural filters. Pass null to search everything.",
                "properties": {
                    "sectors": {
                        "type": ["array", "null"],
                        "items": {"type": "string"},
                        "description": (
                            "Optional sector restriction. Sector labels in the corpus are "
                            "short names like 'finance' or 'logistics'; a guess that does "
                            "not match is ignored and the items say filters_ignored=true. "
                            "Prefer null unless the transcript names a sector explicitly."
                        ),
                    },
                    "component_type": {
                        "type": ["string", "null"],
                        "description": "Free-text hint about the kind of component.",
                    },
                    "year_min": {"type": ["integer", "null"], "description": "Earliest year."},
                    "year_max": {"type": ["integer", "null"], "description": "Latest year."},
                },
                "required": ["sectors", "component_type", "year_min", "year_max"],
                "additionalProperties": False,
            },
        },
        "required": ["query", "filters"],
        "additionalProperties": False,
    },
    "strict": True,
}

CALCULATE_ESTIMATE_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "calculate_estimate",
    "description": (
        "Deterministically compute an effort estimate in engineer-hours from a set of "
        "components and their historical reference amounts. For each component it takes "
        "the median of the reference_amounts and adds a fixed contingency buffer, then "
        "sums the components. Call this once you have reference amounts for every "
        "component. It does NOT call a model — pure arithmetic, so it is reproducible. A "
        "component with no reference amounts costs 0 and is flagged unbudgeted."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "components": {
                "type": "array",
                "description": "The components to cost.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Component name."},
                        "reference_amounts": {
                            "type": "array",
                            "items": {"type": "number"},
                            "description": (
                                "Historical hours for analogous work, from search_budgets. "
                                "May be empty if nothing was found (then flagged)."
                            ),
                        },
                    },
                    "required": ["name", "reference_amounts"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["components"],
        "additionalProperties": False,
    },
    "strict": True,
}

VALIDATE_ESTIMATE_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "validate_estimate",
    "description": (
        "Run sanity-check guardrails over a finished estimate before returning it. It "
        "flags components with no historical reference, components whose hours are far "
        "outside the range of their references, a total that does not match the sum of "
        "the components, and non-positive or implausibly large totals. Call this as the "
        "LAST step, once you have a full estimate, and address any issues before giving "
        "your final answer. Returns {ok, issues}."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "components": {
                "type": "array",
                "description": "The estimate's components, with final hours and references.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "estimated_hours": {"type": "number"},
                        "reference_amounts": {"type": "array", "items": {"type": "number"}},
                    },
                    "required": ["name", "estimated_hours", "reference_amounts"],
                    "additionalProperties": False,
                },
            },
            "total_hours": {"type": "number", "description": "The estimate's grand total."},
        },
        "required": ["components", "total_hours"],
        "additionalProperties": False,
    },
    "strict": True,
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    SEARCH_BUDGETS_TOOL,
    CALCULATE_ESTIMATE_TOOL,
    VALIDATE_ESTIMATE_TOOL,
]


# --------------------------------------------------------------------------- #
# Retrieval backend (injectable)                                              #
# --------------------------------------------------------------------------- #
RetrievalBackend = Callable[[SearchBudgetsArgs], Awaitable[list[dict[str, Any]]]]


async def default_retrieval_backend(args: SearchBudgetsArgs) -> list[dict[str, Any]]:
    """Wrap the real retrieval pipeline for one component query.

    Calls ``retrieve(query=…)`` — our pipeline embeds the text itself, so a caller
    passes the query string, never a vector.

    ``sectors`` and the year window are post-filters here because the store filters
    on distance only. They are **fail-soft**: the model guesses sector names in free
    text ("Fintech", "Financial Services") that rarely match a corpus label
    ("finance") exactly, and a strict filter would silently return nothing for a
    perfectly good query. So when the filters match nothing but the unfiltered
    search had hits, the unfiltered hits are returned and ``filters_ignored`` says
    so — the agent can see why its filter had no effect instead of concluding the
    corpus is empty.
    """
    from app.config import get_settings
    from app.generation.rag.retrieval.pipeline import retrieve

    settings = get_settings()
    result = await retrieve(
        query=args.query,
        top_k=settings.AGENT_SEARCH_TOP_K,
        search_mode=settings.RETRIEVAL_SEARCH_MODE,
        rerank=settings.RERANKER_ENABLED,
        rrf_k=settings.RRF_K,
        rerank_top_n=settings.RERANK_TOP_N,
        distance_threshold=settings.AGENT_SEARCH_DISTANCE_THRESHOLD,
    )

    items = [_item_of(chunk) for chunk in result.chunks]
    filters = args.filters
    if filters is None:
        return items

    filtered = [item for item in items if _passes(item, filters)]
    if filtered or not items:
        return filtered

    # Fail-soft: the filter matched nothing but the search did have hits.
    log.info(
        "agent_tool_filter_matched_nothing",
        query=args.query,
        sectors=filters.sectors,
        year_min=filters.year_min,
        year_max=filters.year_max,
        unfiltered=len(items),
    )
    return [dict(item, filters_ignored=True) for item in items]


def _item_of(chunk: Any) -> dict[str, Any]:
    return {
        "id": chunk.chunk_id,
        "content_preview": " ".join(chunk.content.split())[:CONTENT_PREVIEW_CHARS],
        "sector": chunk.sector,
        "project_year": chunk.project_year,
        "budget_id": chunk.budget_id,
        "estimated_hours": chunk.estimated_hours,
    }


def _passes(item: dict[str, Any], filters: Any) -> bool:
    """Whether one item satisfies the structural filters (case-insensitive sector)."""
    if filters.sectors:
        wanted = {sector.strip().lower() for sector in filters.sectors}
        if str(item.get("sector") or "").strip().lower() not in wanted:
            return False
    year = item.get("project_year") or 0
    if filters.year_min is not None and year < filters.year_min:
        return False
    if filters.year_max is not None and year > filters.year_max:
        return False
    return True


# --------------------------------------------------------------------------- #
# Tool implementations                                                        #
# --------------------------------------------------------------------------- #
async def search_budgets(raw_args: dict[str, Any], *, backend: RetrievalBackend) -> dict[str, Any]:
    """Retrieve historical items for one component.

    Arguments are validated *before* the backend is called, so an empty query is a
    validation error and costs no retrieval.
    """
    args = SearchBudgetsArgs.model_validate(raw_args)
    items = await backend(args)
    hours = [it["estimated_hours"] for it in items if it.get("estimated_hours") is not None]
    if items:
        summary = f"{len(items)} historical items for {args.query!r}; hours={hours}"
        if any(item.get("filters_ignored") for item in items):
            summary += " (your filters matched nothing, so they were ignored)"
    else:
        summary = f"no historical items for {args.query!r}"
    log.info("agent_tool_search_budgets", query=args.query, results=len(items))
    return {"items": items, "count": len(items), "summary": summary}


def calculate_estimate(raw_args: dict[str, Any]) -> dict[str, Any]:
    """Cost the components deterministically. No LLM."""
    args = CalculateEstimateArgs.model_validate(raw_args)
    breakdown: list[dict[str, Any]] = []
    total = 0.0
    for component in args.components:
        refs = component.reference_amounts
        if refs:
            central = statistics.median(refs)
            hours = round(central * (1 + CONTINGENCY_FACTOR), 1)
            unbudgeted = False
        else:
            # No reference to anchor on: cost nothing and flag it rather than
            # inventing a number. The agent should notice and search again.
            hours = 0.0
            unbudgeted = True
        total += hours
        breakdown.append(
            {
                "name": component.name,
                "reference_count": len(refs),
                "estimated_hours": hours,
                "unbudgeted": unbudgeted,
            }
        )
    total = round(total, 1)
    log.info("agent_tool_calculate_estimate", components=len(breakdown), total_hours=total)
    return {
        "components": breakdown,
        "total_hours": total,
        "contingency_factor": CONTINGENCY_FACTOR,
        "summary": f"total={total}h across {len(breakdown)} components",
    }


def validate_estimate(raw_args: dict[str, Any]) -> dict[str, Any]:
    """S4-style guardrails over the final estimate. No LLM."""
    args = ValidateEstimateArgs.model_validate(raw_args)
    issues: list[str] = []
    component_sum = 0.0

    for component in args.components:
        component_sum += component.estimated_hours
        if not component.reference_amounts:
            issues.append(f"{component.name!r} has no historical reference (unbudgeted).")
            continue
        low = min(component.reference_amounts) * 0.5
        high = max(component.reference_amounts) * 2.0
        if not (low <= component.estimated_hours <= high):
            issues.append(
                f"{component.name!r} estimate {component.estimated_hours}h is outside the "
                f"plausible range [{round(low, 1)}, {round(high, 1)}]h implied by its references."
            )

    if args.total_hours <= 0:
        issues.append("Total hours is non-positive.")
    if abs(component_sum - args.total_hours) > 0.5:
        issues.append(
            f"Total {args.total_hours}h does not match the sum of components "
            f"({round(component_sum, 1)}h)."
        )
    if args.total_hours > MAX_PLAUSIBLE_TOTAL_HOURS:
        issues.append(f"Total {args.total_hours}h is implausibly large for one project.")

    ok = not issues
    log.info("agent_tool_validate_estimate", ok=ok, issues=len(issues))
    return {
        "ok": ok,
        "issues": issues,
        "summary": "estimate passed all guardrails" if ok else f"{len(issues)} issue(s) found",
    }


async def dispatch_tool(
    name: str, raw_args: dict[str, Any], *, backend: RetrievalBackend
) -> dict[str, Any]:
    """Route a tool call to its implementation.

    Raises for an unknown tool name; the loop maps any raised exception (including
    ``ValidationError`` from bad arguments) to an error string the model can read.
    """
    if name == "search_budgets":
        return await search_budgets(raw_args, backend=backend)
    if name == "calculate_estimate":
        return calculate_estimate(raw_args)
    if name == "validate_estimate":
        return validate_estimate(raw_args)
    raise ValueError(f"Unknown tool: {name!r}")


# --------------------------------------------------------------------------- #
# Session 13 — the hours-recovery tool set (search_budgets + derive).         #
# --------------------------------------------------------------------------- #
ConsensusFn = Callable[[list[tuple[int, float]]], tuple[int, float, float]]

DERIVE_TASK_HOURS_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "derive_task_hours",
    "description": (
        "Compute a task's hours from historical analogues via distance-weighted "
        "consensus. Pass the neighbours exactly as search_budgets returned them. It "
        "does NOT call a model — pure arithmetic. With no usable neighbours it "
        "reports has_match=false rather than inventing a number."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "module": {"type": "string", "description": "The module the task belongs to."},
            "task": {"type": "string", "description": "The task name."},
            "neighbors": {
                "type": "array",
                "description": "Historical analogues from search_budgets.",
                "items": {
                    "type": "object",
                    "properties": {
                        "estimated_hours": {"type": "integer", "minimum": 0},
                        "distance": {"type": "number", "minimum": 0},
                        "source_id": {"type": ["integer", "null"]},
                        "budget_id": {"type": ["string", "null"]},
                    },
                    "required": ["estimated_hours", "distance", "source_id", "budget_id"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["module", "task", "neighbors"],
        "additionalProperties": False,
    },
    "strict": True,
}

TOOL_SCHEMAS_RECOVERY: list[dict[str, Any]] = [SEARCH_BUDGETS_TOOL, DERIVE_TASK_HOURS_TOOL]


def derive_task_hours(raw_args: dict[str, Any], *, consensus_fn: ConsensusFn) -> dict[str, Any]:
    """Validate arguments, then let the injected consensus compute the hours."""
    from app.generation.agentic.agent_schemas import DeriveTaskHoursArgs

    args = DeriveTaskHoursArgs.model_validate(raw_args)
    neighbors = [(n.estimated_hours, n.distance) for n in args.neighbors]
    if not neighbors:
        return {
            "module": args.module,
            "task": args.task,
            "has_match": False,
            "estimated_hours": None,
            "reliability": None,
            "summary": f"no usable analogue for {args.task!r}; left unmatched",
        }
    hours, reliability, _dispersion = consensus_fn(neighbors)
    return {
        "module": args.module,
        "task": args.task,
        "has_match": True,
        "estimated_hours": int(hours),
        "reliability": reliability,
        "summary": f"{args.task!r}: {int(hours)}h (reliability {reliability})",
    }


async def dispatch_recovery_tool(
    name: str, raw_args: dict[str, Any], *, backend: "RetrievalBackend", consensus_fn: ConsensusFn
) -> dict[str, Any]:
    """Dispatch one recovery-loop tool call. Unknown names raise."""
    if name == "search_budgets":
        return await search_budgets(raw_args, backend=backend)
    if name == "derive_task_hours":
        return derive_task_hours(raw_args, consensus_fn=consensus_fn)
    raise ValueError(f"unknown recovery tool: {name!r}")
