"""The Session-13 retrieval backend (``rag/agent_retrieval.py``).

Hermetic: the real ``retrieve()`` is replaced with a fake that returns canned
chunks. The contract is the item dict the agent's ``search_budgets`` reads.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.config import Settings
from app.generation.rag.agent_retrieval import make_retrieval_backend


def _hermetic(monkeypatch):
    monkeypatch.setattr(
        "app.config.get_settings",
        lambda: Settings(_env_file=None, DEEPSEEK_API_KEY="k"),
    )


def _chunk(**kw):
    base = dict(chunk_id=1, content=" payments backend ", sector="finance",
                budget_id="B-1", estimated_hours=40.0, distance=0.2)
    base.update(kw)
    return SimpleNamespace(**base)


def _retrieve_returning(chunks, captured):
    async def _fn(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(chunks=list(chunks))

    return _fn


def test_backend_maps_chunks_and_passes_chunk_types(monkeypatch) -> None:
    _hermetic(monkeypatch)
    captured: dict = {}
    monkeypatch.setattr(
        "app.generation.rag.retrieval.pipeline.retrieve",
        _retrieve_returning([_chunk()], captured),
    )
    backend = make_retrieval_backend(top_k=3, distance_threshold=0.6)
    items = asyncio.run(backend("payments backend", None))
    assert items[0]["estimated_hours"] == 40.0
    assert items[0]["distance"] == 0.2
    assert items[0]["content_preview"] == "payments backend"
    assert captured["chunk_types"] == ["historical_task"]
    assert captured["top_k"] == 3


def test_lexical_only_chunk_gets_distance_one(monkeypatch) -> None:
    _hermetic(monkeypatch)
    monkeypatch.setattr(
        "app.generation.rag.retrieval.pipeline.retrieve",
        _retrieve_returning([_chunk(distance=None)], {}),
    )
    items = asyncio.run(make_retrieval_backend()("q", None))
    assert items[0]["distance"] == 1.0


def test_sector_filter_keeps_only_matching_rows(monkeypatch) -> None:
    _hermetic(monkeypatch)
    chunks = [_chunk(sector="finance"), _chunk(chunk_id=2, sector="logistics")]
    monkeypatch.setattr(
        "app.generation.rag.retrieval.pipeline.retrieve",
        _retrieve_returning(chunks, {}),
    )
    items = asyncio.run(make_retrieval_backend()("q", ["finance"]))
    assert [i["sector"] for i in items] == ["finance"]
