"""Postgres checkpointer wiring for the estimation graphs (Session 13, Levels 2 + live).

The graphs persist their state per ``thread_id`` in the SAME project Postgres that
holds the pgvector embeddings — the checkpointer creates its own tables
(``checkpoints``, ``checkpoint_writes``, ``checkpoint_blobs``) and coexists with them.
No new infrastructure.

LangGraph's ``AsyncPostgresSaver`` is built on **psycopg3 (async)**, so it wants a
plain libpq DSN (``postgresql://user:pass@host/db``) — NOT the SQLAlchemy
``postgresql+psycopg://`` / ``+asyncpg`` forms. ``saver_conninfo`` derives it from the
single ``DATABASE_URL`` by stripping the driver token.

The saver is opened over a **connection pool**, not a single connection. Session 13
live pauses the graph for a human, and a pause can outlive one connection: an idle
timeout or a network reset would otherwise leave a resume failing at ``aget_state``.
The pool reconnects, which is why the reference switched to it in the live session.

The app falls back to a ``MemorySaver`` when this cannot open (SQLite default, or a
Postgres that is unreachable); the response labels which checkpointer ran, so
non-resumability is never silent (spec 026, decision D6).
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

import structlog
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.config import Settings, get_settings

log = structlog.get_logger(__name__)

#: The AsyncPostgresSaver requires connections in this shape — the same kwargs
#: ``from_conn_string`` sets internally. ``autocommit`` because the saver manages its
#: own transactions; ``prepare_threshold=0`` because pgbouncer-style poolers reject
#: server-side prepared statements; ``dict_row`` because the saver reads rows by key.
_CONNECTION_KWARGS = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}

#: One warm connection is enough for a single-process service; ten bounds a burst of
#: concurrent runs (a ``Send`` fan-out can reach the saver from several branches).
_POOL_MIN_SIZE = 1
_POOL_MAX_SIZE = 10


def saver_conninfo(settings: Settings | None = None) -> str:
    """Return a plain libpq DSN for ``AsyncPostgresSaver`` from ``DATABASE_URL``.

    ``postgresql+psycopg://…`` / ``postgresql+asyncpg://…`` → ``postgresql://…``.
    """
    url = (settings or get_settings()).DATABASE_URL
    if "+psycopg" in url:
        return url.replace("+psycopg", "")
    if "+asyncpg" in url:
        return url.replace("+asyncpg", "")
    return url


def is_postgres(url: str) -> bool:
    """True when ``url`` targets Postgres (the saver needs one)."""
    return url.startswith("postgresql://") or url.startswith("postgresql+")


@asynccontextmanager
async def open_checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    """Open a pooled ``AsyncPostgresSaver`` over the project Postgres and set it up.

    ``setup()`` is idempotent — it creates the checkpointer tables on first run and is
    a no-op afterwards — so calling it on every startup is safe. Use as an async
    context manager so the pool is closed on shutdown, including when ``setup()``
    fails.

    The pool is built with ``open=False`` and opened explicitly with ``wait=True``, so
    a failed connection surfaces here (and the caller falls back to ``MemorySaver``)
    instead of on the first request.
    """
    conninfo = saver_conninfo()
    pool = AsyncConnectionPool(
        conninfo=conninfo,
        min_size=_POOL_MIN_SIZE,
        max_size=_POOL_MAX_SIZE,
        kwargs=_CONNECTION_KWARGS,
        open=False,
    )
    try:
        await pool.open(wait=True)
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()
        log.info("graph_checkpointer_ready", pool_max=_POOL_MAX_SIZE)
        yield checkpointer
    finally:
        await pool.close()
