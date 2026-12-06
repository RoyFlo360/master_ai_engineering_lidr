"""Retrieval backend for the Session-13 two-phase agent's ``search_budgets``.

Lives in ``rag`` (not ``agentic``) because it **wraps** the retrieval pipeline over
the historical-task corpus — that is rag's territory. The agentic loop only holds
a structural callable and receives one of these closures injected by the
conductor, so neither sibling imports the other (``rules/development.md``).

It restricts to ``historical_task`` chunks: those carry the recorded engineer-hours
the per-task consensus needs. The zero-arg ``default_retrieval_backend`` is the
factory with both defaults, for a caller that wants the settings-derived knobs.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

import structlog

from app.embedding_pipeline.store.repository import HISTORICAL_TASK

log = structlog.get_logger(__name__)

CONTENT_PREVIEW_CHARS = 160

#: Async callable ``(query, sectors) -> list[dict]``. Structural params keep the
#: coupling out: ``agentic`` never imports ``rag``.
RetrievalBackend = Callable[[str, list[str] | None], Awaitable[list[dict[str, Any]]]]


def make_retrieval_backend(
    top_k: int | None = None,
    distance_threshold: float | None = None,
) -> RetrievalBackend:
    """Build a backend over the real retrieval pipeline (historical tasks only).

    ``top_k`` / ``distance_threshold`` fall back to ``TASK_HOURS_TOP_K`` /
    ``TASK_HOURS_DISTANCE_THRESHOLD`` when ``None``, so a run can tune the search
    without touching global settings.
    """

    async def _backend(query: str, sectors: list[str] | None) -> list[dict[str, Any]]:
        from app.config import get_settings
        from app.generation.rag.retrieval.pipeline import retrieve

        settings = get_settings()
        result = await retrieve(
            query=query,
            top_k=top_k if top_k is not None else settings.TASK_HOURS_TOP_K,
            distance_threshold=(
                distance_threshold
                if distance_threshold is not None
                else settings.TASK_HOURS_DISTANCE_THRESHOLD
            ),
            chunk_types=[HISTORICAL_TASK],
        )
        items: list[dict[str, Any]] = []
        wanted = {s.strip().lower() for s in sectors} if sectors else None
        for chunk in result.chunks:
            if wanted is not None and str(getattr(chunk, "sector", "")).lower() not in wanted:
                continue
            distance = getattr(chunk, "distance", None)
            items.append(
                {
                    "id": chunk.chunk_id,
                    "content_preview": " ".join(str(chunk.content).split())[
                        :CONTENT_PREVIEW_CHARS
                    ],
                    "sector": getattr(chunk, "sector", None),
                    "budget_id": getattr(chunk, "budget_id", None),
                    "estimated_hours": getattr(chunk, "estimated_hours", None),
                    # A lexical-only hit has no distance (gotcha 75); weight it at
                    # the farthest-but-valid value rather than dropping it.
                    "distance": float(distance) if distance is not None else 1.0,
                }
            )
        return items

    return _backend


#: The zero-arg default the loop uses when no per-run override is injected.
default_retrieval_backend: RetrievalBackend = make_retrieval_backend()


def make_args_backend(top_k: int | None = None, distance_threshold: float | None = None):
    """A ``RetrievalBackend`` adapter: ``(args) -> items`` over the two-arg factory.

    TWO protocols exist and they are not interchangeable:

    * ``make_retrieval_backend`` returns ``(query, sectors) -> items`` — what the
      Session-13 live fan-out calls directly;
    * ``agent_tools.RetrievalBackend`` is ``(args) -> items``, because
      ``agent_tools.search_budgets`` validates the model's raw arguments into a
      ``SearchBudgetsArgs`` and hands THAT to the backend.

    The supervisor reaches retrieval through ``dispatch_tool``, so it needs the second
    shape. Handing it the first silently raises ``TypeError`` inside the guarded
    dispatch, which the dispatcher maps to a soft ``error`` row — the search then returns
    nothing and the estimate looks ungrounded for no visible reason.
    """
    two_arg = make_retrieval_backend(top_k, distance_threshold)

    async def _from_args(args):  # args: SearchBudgetsArgs
        sectors = None
        filters = getattr(args, "filters", None)
        if filters is not None:
            sectors = filters.sectors
        return await two_arg(args.query, sectors)

    return _from_args
