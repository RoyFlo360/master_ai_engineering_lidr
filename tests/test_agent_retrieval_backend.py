"""Tests for the agent's retrieval adapter and its structural filters (Session 12).

``default_retrieval_backend`` wraps the real pipeline; these tests replace
``retrieve`` with a fake and pin the filter semantics. The fail-soft rule is the
one that matters: a filter the model guessed wrong must not empty a good search.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import app.generation.agentic.agent_tools as tools
from app.generation.agentic.agent_schemas import SearchBudgetsArgs, SearchBudgetsFilters
from app.generation.rag.retrieval.schemas import RetrievalResult, RetrievedChunk


def _chunk(chunk_id: int, sector: str, year: int, hours: float | None = 100.0) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=chunk_id,
        chunk_type="budget_component",
        content=f"component {chunk_id}",
        sector=sector,
        project_year=year,
        estimated_hours=hours,
    )


@pytest.fixture
def fake_retrieve(monkeypatch):
    """Replace the pipeline with three finance/2024 chunks and one logistics/2022."""

    async def _retrieve(**kwargs):
        return RetrievalResult(
            chunks=[
                _chunk(1, "finance", 2024),
                _chunk(2, "finance", 2024),
                _chunk(3, "logistics", 2022),
            ],
            search_mode="vector",
            rerank=False,
            candidates_evaluated=3,
            search_time_ms=1,
        )

    monkeypatch.setattr(
        "app.generation.rag.retrieval.pipeline.retrieve", _retrieve
    )
    return _retrieve


def _run(filters: SearchBudgetsFilters | None) -> list[dict]:
    args = SearchBudgetsArgs(query="auth backend", filters=filters)
    return asyncio.run(tools.default_retrieval_backend(args))


def test_no_filters_returns_every_hit_with_its_hours(fake_retrieve) -> None:
    items = _run(None)

    assert len(items) == 3
    assert items[0]["estimated_hours"] == 100.0


def test_matching_sector_filter_keeps_only_that_sector(fake_retrieve) -> None:
    items = _run(SearchBudgetsFilters(sectors=["finance"]))

    assert len(items) == 2
    assert {item["sector"] for item in items} == {"finance"}


def test_sector_matching_is_case_insensitive(fake_retrieve) -> None:
    items = _run(SearchBudgetsFilters(sectors=["Finance"]))

    assert len(items) == 2


def test_a_year_window_filters_the_results(fake_retrieve) -> None:
    items = _run(SearchBudgetsFilters(year_min=2023))

    assert len(items) == 2
    assert all(item["project_year"] >= 2023 for item in items)


def test_a_sector_that_matches_nothing_returns_the_unfiltered_hits(fake_retrieve) -> None:
    """A guessed sector label must not empty a good search."""
    items = _run(SearchBudgetsFilters(sectors=["Fintech", "Financial Services"]))

    assert len(items) == 3
    assert all(item.get("filters_ignored") is True for item in items)


def test_the_summary_says_when_filters_were_ignored(fake_retrieve) -> None:
    async def backend(args):
        return [{"id": 1, "estimated_hours": 100.0, "filters_ignored": True}]

    result = asyncio.run(tools.search_budgets({"query": "auth", "filters": None}, backend=backend))

    # Both halves matter: the count must survive AND the note must be appended
    # (a `+=` that becomes `=` drops the count and still says "ignored").
    assert "1 historical items" in result["summary"]
    assert "ignored" in result["summary"]


# --------------------------------------------------------------------------- #
# The two backend protocols, and the adapter between them                     #
# --------------------------------------------------------------------------- #
def test_make_args_backend_accepts_the_validated_arguments_object(monkeypatch) -> None:
    """`dispatch_tool` calls `backend(args)`; the two-arg factory needs (query, sectors).

    Without this adapter the call raised TypeError inside the guarded dispatch, which the
    dispatcher records as a soft `error` row — so the search returned nothing and the
    estimate looked ungrounded for no visible reason.
    """
    from app.generation.rag import agent_retrieval as ar
    from app.generation.agentic.agent_schemas import SearchBudgetsArgs, SearchBudgetsFilters

    seen: list[tuple] = []

    def _fake_two_arg(top_k=None, distance_threshold=None):
        async def _backend(query, sectors):
            seen.append((query, sectors))
            return [{"id": 1, "estimated_hours": 40.0}]

        return _backend

    monkeypatch.setattr(ar, "make_retrieval_backend", _fake_two_arg)
    backend = ar.make_args_backend(5, 0.65)
    args = SearchBudgetsArgs(
        query="Billing (backend)",
        filters=SearchBudgetsFilters(
            sectors=["finance"], component_type="backend", year_min=None, year_max=None
        ),
    )

    items = asyncio.run(backend(args))
    assert items == [{"id": 1, "estimated_hours": 40.0}]
    assert seen == [("Billing (backend)", ["finance"])]


def test_make_args_backend_tolerates_missing_filters(monkeypatch) -> None:
    from app.generation.rag import agent_retrieval as ar

    async def _fake_two_arg(query, sectors):
        return [{"sectors": sectors}]

    monkeypatch.setattr(ar, "make_retrieval_backend", lambda *a, **k: _fake_two_arg)

    class _Args:
        query = "q"

    assert asyncio.run(ar.make_args_backend()(_Args())) == [{"sectors": None}]