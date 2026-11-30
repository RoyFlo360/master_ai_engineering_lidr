"""Per-task hours consensus (``task_hours.py``).

Hermetic: a fake ``retrieve_fn`` returns canned chunks, no database, no embedder.
The consensus arithmetic and the ``has_match`` rule are the contract.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.generation.rag.task_hours import (
    compose_task_search_text,
    distance_weighted_consensus,
    estimate_all,
    estimate_one,
)


def _chunk(*, chunk_id: int, hours: float | None, distance: float | None, budget_id="B-1"):
    return SimpleNamespace(
        chunk_id=chunk_id, estimated_hours=hours, distance=distance, budget_id=budget_id
    )


def _retriever(chunks):
    async def _fn(**kwargs):
        return SimpleNamespace(chunks=list(chunks))

    return _fn


def test_compose_task_search_text_names_module_and_task() -> None:
    text = compose_task_search_text("Billing", "Invoice PDF", "Generate invoices.")
    assert "Module: Billing" in text
    assert "Task: Invoice PDF" in text
    assert "Generate invoices." in text


def test_consensus_of_equal_neighbours_is_that_value() -> None:
    hours, reliability, dispersion = distance_weighted_consensus([(40, 0.1), (40, 0.1)])
    assert hours == 40
    assert dispersion == 0.0
    assert 0.0 <= reliability <= 1.0


def test_consensus_weights_closer_neighbours_more() -> None:
    hours, _reliability, _dispersion = distance_weighted_consensus([(40, 0.05), (100, 0.9)])
    # the close 40h neighbour dominates, so the result is well under the midpoint
    assert hours < 70


def test_a_task_with_no_neighbours_has_no_match_and_no_hours() -> None:
    estimate = asyncio.run(
        estimate_one(
            "Billing",
            "Invoice PDF",
            None,
            top_k=5,
            distance_threshold=0.65,
            retrieve_fn=_retriever([]),
        )
    )
    assert estimate.has_match is False
    assert estimate.estimated_hours is None


def test_hourless_neighbours_are_skipped() -> None:
    # Only the row with hours contributes; the hour-less one is not an analogy.
    estimate = asyncio.run(
        estimate_one(
            "Billing",
            "Invoice PDF",
            None,
            top_k=5,
            distance_threshold=0.65,
            retrieve_fn=_retriever([_chunk(chunk_id=1, hours=None, distance=0.1)]),
        )
    )
    assert estimate.has_match is False


def test_estimate_one_grounds_on_neighbours() -> None:
    chunks = [
        _chunk(chunk_id=1, hours=40.0, distance=0.10),
        _chunk(chunk_id=2, hours=42.0, distance=0.12),
    ]
    estimate = asyncio.run(
        estimate_one(
            "Billing",
            "Invoice PDF",
            None,
            top_k=5,
            distance_threshold=0.65,
            retrieve_fn=_retriever(chunks),
        )
    )
    assert estimate.has_match is True
    assert estimate.estimated_hours in (40, 41, 42)
    assert estimate.reliability is not None
    assert len(estimate.neighbors) == 2


def test_lexical_only_neighbour_is_weighted_not_dropped() -> None:
    chunks = [_chunk(chunk_id=1, hours=40.0, distance=None)]
    estimate = asyncio.run(
        estimate_one(
            "Billing",
            "Invoice PDF",
            None,
            top_k=5,
            distance_threshold=0.65,
            retrieve_fn=_retriever(chunks),
        )
    )
    assert estimate.has_match is True
    assert estimate.neighbors[0].distance == 1.0


def test_synthesis_off_reports_no_range() -> None:
    chunks = [_chunk(chunk_id=1, hours=20.0, distance=0.1), _chunk(chunk_id=2, hours=200.0, distance=0.2)]
    estimate = asyncio.run(
        estimate_one(
            "X",
            "Y",
            None,
            top_k=5,
            distance_threshold=0.65,
            synthesis=False,
            retrieve_fn=_retriever(chunks),
        )
    )
    assert estimate.hours_range is None


def test_synthesis_on_reports_a_range_for_contradicting_neighbours() -> None:
    chunks = [_chunk(chunk_id=1, hours=20.0, distance=0.1), _chunk(chunk_id=2, hours=200.0, distance=0.2)]
    estimate = asyncio.run(
        estimate_one(
            "X",
            "Y",
            None,
            top_k=5,
            distance_threshold=0.65,
            synthesis=True,
            contradiction_threshold=0.35,
            retrieve_fn=_retriever(chunks),
        )
    )
    assert estimate.hours_range is not None
    assert estimate.hours_range.low == 20
    assert estimate.hours_range.high == 200


def test_estimate_all_covers_every_task_in_order() -> None:
    modules = [
        SimpleNamespace(
            name="Billing",
            tasks=[
                SimpleNamespace(name="Invoice PDF", description=None),
                SimpleNamespace(name="Checkout", description=None),
            ],
        )
    ]
    result = asyncio.run(
        estimate_all(
            modules,
            top_k=5,
            distance_threshold=0.65,
            synthesis=False,
            retrieve_fn=_retriever([_chunk(chunk_id=1, hours=40.0, distance=0.1)]),
        )
    )
    assert [t.task for t in result.tasks] == ["Invoice PDF", "Checkout"]
    assert all(t.has_match for t in result.tasks)
