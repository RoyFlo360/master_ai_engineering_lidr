"""Per-task hours by distance-weighted neighbour consensus (Session 13).

The structure phase produces modules → tasks **without** hours. This module
derives each task's hours from the historical-task corpus
(``chunk_type='historical_task'``, built by ``scripts/build_task_corpus.py``):

1. compose a search text from the task (module + name + description),
2. retrieve the nearest historical tasks (restricted to ``historical_task``),
3. combine the neighbours' recorded ``estimated_hours`` into one number by a
   DISTANCE-WEIGHTED CONSENSUS, with a reliability score that blends how close the
   neighbours are with how much they agree.

A task whose nearest neighbour is farther than the distance threshold gets NO
hours (``has_match=False``) — never an invented ``0``. When the neighbours
disagree, contradiction synthesis (``quality.synthesis``) reports a range instead
of a false point, but only when ``SYNTHESIS_ENABLED`` resolves true.

Reuses ``retrieval.pipeline.retrieve`` — it does not re-implement retrieval. The
``retrieve_fn`` seam lets a test swap in a fake with no database.
"""

from __future__ import annotations

import statistics
from typing import Any, Awaitable, Callable

import structlog

from app.embedding_pipeline.store.repository import HISTORICAL_TASK
from app.generation.rag.quality.synthesis import CONTRADICTION_THRESHOLD, synthesize_range
from app.generation.rag.schemas import (
    TaskHoursEstimate,
    TaskHoursResult,
    TaskNeighbor,
)

log = structlog.get_logger(__name__)

#: Floor on the inverse-distance weight so an exact match (distance ≈ 0) does not
#: blow up to an infinite weight and silence every other neighbour.
_WEIGHT_EPS = 1e-3

#: A retriever is ``retrieve(**kwargs) -> RetrievalResult``; injectable for tests.
RetrieveFn = Callable[..., Awaitable[Any]]


def compose_task_search_text(module: str, name: str, description: str | None) -> str:
    """Build the embeddable query text for one task.

    Mirrors the shape of the historical-task chunk text (module + task name +
    description) so query and corpus live in the same vocabulary space.
    """
    parts: list[str] = []
    if module:
        parts.append(f"Module: {module}")
    parts.append(f"Task: {name}")
    if description:
        parts.append(description)
    return "\n".join(parts)


def distance_weighted_consensus(
    neighbors: list[tuple[int, float]],
) -> tuple[int, float, float]:
    """Distance-weighted consensus over ``(hours, distance)`` neighbours.

    Returns ``(hours, reliability, dispersion)``:

    * ``hours`` — inverse-distance weighted mean of the neighbour hours, rounded.
    * ``reliability`` — ``weighted_similarity * (1 - min(dispersion, 1))`` in
      ``[0, 1]``: high only when the neighbours are both CLOSE and in AGREEMENT.
    * ``dispersion`` — coefficient of variation of the neighbour hours (std/mean),
      a transparent "how much do they disagree" number.

    Precondition: ``neighbors`` is non-empty (the caller handles the no-match case
    before calling this).
    """
    weights = [1.0 / (_WEIGHT_EPS + dist) for _hours, dist in neighbors]
    total_w = sum(weights)
    hours_values = [hours for hours, _dist in neighbors]

    weighted_hours = sum(w * h for w, (h, _d) in zip(weights, neighbors)) / total_w
    weighted_similarity = (
        sum(w * max(0.0, 1.0 - dist) for w, (_h, dist) in zip(weights, neighbors)) / total_w
    )

    mean_hours = statistics.fmean(hours_values)
    if len(hours_values) > 1 and mean_hours > 0:
        dispersion = statistics.pstdev(hours_values) / mean_hours
    else:
        dispersion = 0.0

    reliability = weighted_similarity * (1.0 - min(dispersion, 1.0))
    reliability = max(0.0, min(1.0, reliability))
    return round(weighted_hours), round(reliability, 3), round(dispersion, 3)


def _neighbors_of(chunks: list[Any]) -> list[TaskNeighbor]:
    """Map retrieval chunks to ``TaskNeighbor``s, skipping hour-less rows.

    A lexical-only chunk has ``distance=None`` (gotcha 75); it is still a usable
    analogue, so it is weighted with distance ``1.0`` (the farthest-but-valid
    weight) rather than dropped or given a sentinel in the contract.
    """
    neighbors: list[TaskNeighbor] = []
    for chunk in chunks:
        hours = getattr(chunk, "estimated_hours", None)
        if hours is None:
            continue
        distance = getattr(chunk, "distance", None)
        neighbors.append(
            TaskNeighbor(
                chunk_id=int(chunk.chunk_id),
                budget_id=getattr(chunk, "budget_id", None),
                estimated_hours=int(round(float(hours))),
                distance=float(distance) if distance is not None else 1.0,
            )
        )
    return neighbors


async def estimate_one(
    module: str,
    name: str,
    description: str | None,
    *,
    top_k: int,
    distance_threshold: float,
    search_mode: str = "vector",
    rerank: bool = False,
    synthesis: bool = False,
    contradiction_threshold: float = CONTRADICTION_THRESHOLD,
    retrieve_fn: RetrieveFn | None = None,
) -> TaskHoursEstimate:
    """Estimate hours for one task from the historical-task corpus."""
    if retrieve_fn is None:
        from app.generation.rag.retrieval.pipeline import retrieve

        retrieve_fn = retrieve

    query = compose_task_search_text(module, name, description)
    result = await retrieve_fn(
        query=query,
        top_k=top_k,
        distance_threshold=distance_threshold,
        search_mode=search_mode,
        rerank=rerank,
        chunk_types=[HISTORICAL_TASK],
    )
    neighbors = _neighbors_of(list(result.chunks))
    if not neighbors:
        log.info("task_hours_no_match", module=module, task=name)
        return TaskHoursEstimate(
            module=module, task=name, description=description, has_match=False
        )

    hours, reliability, _dispersion = distance_weighted_consensus(
        [(n.estimated_hours, n.distance) for n in neighbors]
    )
    hours_range = None
    if synthesis:
        hours_range = synthesize_range(
            [n.estimated_hours for n in neighbors],
            contradiction_threshold=contradiction_threshold,
        )
    return TaskHoursEstimate(
        module=module,
        task=name,
        description=description,
        estimated_hours=int(hours),
        reliability=reliability,
        has_match=True,
        hours_range=hours_range,
        neighbors=neighbors,
    )


async def estimate_all(
    modules: list[Any],
    *,
    top_k: int | None = None,
    distance_threshold: float | None = None,
    search_mode: str = "vector",
    rerank: bool = False,
    synthesis: bool | None = None,
    contradiction_threshold: float | None = None,
    retrieve_fn: RetrieveFn | None = None,
) -> TaskHoursResult:
    """Estimate hours for every task in ``modules`` (submitted order preserved).

    ``modules`` is a list of objects with ``.name`` and ``.tasks`` (each task
    ``.name`` and ``.description``) — both ``WorkModule`` and
    ``TaskHoursModuleInput`` satisfy this.
    """
    from app.config import get_settings

    settings = get_settings()
    resolved_top_k = settings.TASK_HOURS_TOP_K if top_k is None else top_k
    resolved_threshold = (
        settings.TASK_HOURS_DISTANCE_THRESHOLD
        if distance_threshold is None
        else distance_threshold
    )
    resolved_contradiction = (
        settings.TASK_HOURS_CONTRADICTION_THRESHOLD
        if contradiction_threshold is None
        else contradiction_threshold
    )
    resolved_synthesis = settings.SYNTHESIS_ENABLED if synthesis is None else synthesis

    results: list[TaskHoursEstimate] = []
    for module in modules:
        for task in module.tasks:
            results.append(
                await estimate_one(
                    module.name,
                    task.name,
                    getattr(task, "description", None),
                    top_k=resolved_top_k,
                    distance_threshold=resolved_threshold,
                    search_mode=search_mode,
                    rerank=rerank,
                    synthesis=resolved_synthesis,
                    contradiction_threshold=resolved_contradiction,
                    retrieve_fn=retrieve_fn,
                )
            )
    return TaskHoursResult(tasks=results)
