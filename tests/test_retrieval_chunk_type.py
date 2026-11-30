"""The ``chunk_type`` plumbing (Session 13).

The task corpus writes ``historical_task`` chunks into the SAME ``chunks`` table,
and retrieval can restrict to a chunk-type vocabulary. These tests pin the
three places the change touches — ``chunk_type_for_document_type``, the persist
path, and ``ChunkStore.search`` / ``retrieve`` — without a database.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.embedding_pipeline.store.repository import (
    BUDGET_COMPONENT,
    HISTORICAL_TASK,
    ChunkStore,
    chunk_type_for_document_type,
)
from app.generation.rag.retrieval.pipeline import retrieve


class _Result:
    def all(self):
        return []


class _Session:
    """Minimal async session that records the statements it is given."""

    def __init__(self) -> None:
        self.statements = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    async def execute(self, statement):
        self.statements.append(statement)
        return _Result()


def test_document_type_mapping() -> None:
    assert chunk_type_for_document_type("historical_task_breakdown") == HISTORICAL_TASK
    assert chunk_type_for_document_type("anything_else") == BUDGET_COMPONENT


def test_search_without_chunk_types_has_no_predicate() -> None:
    session = _Session()
    asyncio.run(ChunkStore().search(session, query_vector=[0.0], k=3))
    sql = str(session.statements[-1].compile(dialect=postgresql.dialect()))
    assert "chunk_type IN" not in sql


def test_search_with_chunk_types_filters_on_the_column() -> None:
    session = _Session()
    asyncio.run(
        ChunkStore().search(session, query_vector=[0.0], k=3, chunk_types=[HISTORICAL_TASK])
    )
    sql = str(session.statements[-1].compile(dialect=postgresql.dialect()))
    assert "chunk_type IN" in sql


def test_persist_writes_the_requested_chunk_type() -> None:
    added: list = []

    class _PersistSession:
        def add(self, obj) -> None:
            added.append(obj)

        async def flush(self) -> None:
            added[0].id = 1  # assign the document id like a real flush

        def add_all(self, objects) -> None:
            added.extend(objects)

    chunk = SimpleNamespace(text="t", embedding=[0.0] * 3, metadata={})
    asyncio.run(
        ChunkStore().persist_document_with_chunks(
            _PersistSession(),
            source_path="task-corpus::X",
            document_type="historical_task_breakdown",
            doc_metadata={},
            embedded_chunks=[chunk],
            chunk_type=HISTORICAL_TASK,
        )
    )
    chunk_rows = [obj for obj in added if hasattr(obj, "chunk_type")]
    assert chunk_rows and chunk_rows[0].chunk_type == HISTORICAL_TASK


class _FakeStore:
    def __init__(self) -> None:
        self.search_kwargs: dict | None = None

    async def search(self, session, **kwargs):
        self.search_kwargs = kwargs
        return []

    async def search_lexical(self, session, **kwargs):  # pragma: no cover - not hybrid here
        return []


class _FakeEmbedder:
    def embed_one(self, text: str) -> list[float]:
        return [0.0]


class _Ctx:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


def test_retrieve_threads_chunk_types_to_the_store() -> None:
    store = _FakeStore()
    asyncio.run(
        retrieve(
            query="login",
            top_k=2,
            embedder=_FakeEmbedder(),
            session_factory=lambda: _Ctx(),
            store=store,
            chunk_types=[HISTORICAL_TASK],
        )
    )
    assert store.search_kwargs["chunk_types"] == [HISTORICAL_TASK]
