"""The pooled checkpointer (Track L, phase L4).

A human gate can leave a run paused for hours, so a single long-lived connection is
the wrong shape: an idle timeout or a network reset kills it and the resume fails at
``aget_state``. ``open_checkpointer`` therefore opens an ``AsyncConnectionPool`` and
hands the pool to ``AsyncPostgresSaver`` (the saver accepts either a connection or a
pool).

The hermetic tests pin the SHAPE — the constructor arguments, the ``open(wait=True)``
and the ``close()`` on every exit path — because none of that needs a database. The
last test is marked ``postgres`` and only runs with ``TEST_DATABASE_URL`` set; it
proves a pooled saver really round-trips a checkpoint.
"""

from __future__ import annotations

import os

import pytest

from app.config import Settings
from app.domain.graph import checkpointer as checkpointer_module

PASSWORD = "k"
POSTGRES_URL = "postgresql+psycopg://u:p@localhost:5433/db"


def _settings() -> Settings:
    return Settings(_env_file=None, DEEPSEEK_API_KEY=PASSWORD, DATABASE_URL=POSTGRES_URL)


class _FakePool:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.opened = False
        self.opened_wait: bool | None = None
        self.closed = False

    async def open(self, *, wait: bool = False) -> None:
        self.opened = True
        self.opened_wait = wait

    async def close(self) -> None:
        self.closed = True


class _FakeSaver:
    def __init__(self, conn, pipe=None, serde=None) -> None:
        self.conn = conn
        self.setup_called = False

    async def setup(self) -> None:
        self.setup_called = True


def _install_fakes(monkeypatch, *, setup_raises: bool = False):
    """Replace the pool + saver in the module under test, keeping the real code path."""
    pools: list[_FakePool] = []
    savers: list[_FakeSaver] = []

    def _make_pool(**kwargs):
        pool = _FakePool(**kwargs)
        pools.append(pool)
        return pool

    class _Saver(_FakeSaver):
        def __init__(self, conn, pipe=None, serde=None) -> None:
            super().__init__(conn, pipe=pipe, serde=serde)
            savers.append(self)

        async def setup(self) -> None:
            if setup_raises:
                raise RuntimeError("setup exploded")
            self.setup_called = True

    monkeypatch.setattr(checkpointer_module, "AsyncConnectionPool", _make_pool, raising=True)
    monkeypatch.setattr(checkpointer_module, "AsyncPostgresSaver", _Saver, raising=True)
    # ``checkpointer`` binds ``get_settings`` at import (it reads config once at
    # startup), so the module's own name is the seam, not ``app.config``.
    monkeypatch.setattr(checkpointer_module, "get_settings", _settings)
    return pools, savers


def test_the_connection_kwargs_are_the_ones_the_async_saver_requires() -> None:
    from psycopg.rows import dict_row

    assert checkpointer_module._CONNECTION_KWARGS == {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
    }


def test_the_pool_is_bounded_and_opens_lazily(monkeypatch) -> None:
    pools, _savers = _install_fakes(monkeypatch)

    async def _run():
        async with checkpointer_module.open_checkpointer():
            pass

    import asyncio

    asyncio.run(_run())

    assert len(pools) == 1
    kwargs = pools[0].kwargs
    assert kwargs["conninfo"] == "postgresql://u:p@localhost:5433/db"
    assert kwargs["min_size"] == checkpointer_module._POOL_MIN_SIZE == 1
    assert kwargs["max_size"] == checkpointer_module._POOL_MAX_SIZE == 10
    assert kwargs["open"] is False, "the pool must start closed and be opened explicitly"


def test_the_pool_is_opened_waiting_and_closed_on_exit(monkeypatch) -> None:
    pools, _savers = _install_fakes(monkeypatch)

    async def _run():
        async with checkpointer_module.open_checkpointer():
            assert pools[0].opened is True
            assert pools[0].opened_wait is True
            assert pools[0].closed is False
        assert pools[0].closed is True

    import asyncio

    asyncio.run(_run())


def test_the_pool_is_closed_even_when_setup_fails(monkeypatch) -> None:
    pools, _savers = _install_fakes(monkeypatch, setup_raises=True)

    async def _run():
        with pytest.raises(RuntimeError, match="setup exploded"):
            async with checkpointer_module.open_checkpointer():
                pass
        assert pools[0].closed is True, "a failed setup must not leak the pool"

    import asyncio

    asyncio.run(_run())


def test_the_saver_is_built_from_the_pool_and_set_up(monkeypatch) -> None:
    pools, savers = _install_fakes(monkeypatch)

    async def _run():
        async with checkpointer_module.open_checkpointer() as saver:
            assert saver is savers[0]
            assert saver.conn is pools[0]
            assert saver.setup_called is True

    import asyncio

    asyncio.run(_run())


# --------------------------------------------------------------------------- #
# Real database (skipped unless TEST_DATABASE_URL is set)                     #
# --------------------------------------------------------------------------- #
DATABASE_URL = (os.environ.get("TEST_DATABASE_URL") or "").strip()


@pytest.mark.skipif(
    not DATABASE_URL, reason="set TEST_DATABASE_URL to run the real-database tests"
)
@pytest.mark.postgres
def test_a_real_pooled_saver_round_trips_a_checkpoint(monkeypatch) -> None:
    """The pool is not decoration: a checkpoint written through it reads back."""
    import asyncio
    import uuid

    from langgraph.graph import END, START, StateGraph

    real_settings = Settings(
        _env_file=None, DEEPSEEK_API_KEY=PASSWORD, DATABASE_URL=DATABASE_URL
    )
    monkeypatch.setattr(checkpointer_module, "get_settings", lambda: real_settings)

    def noop(state: dict) -> dict:
        return {"seen": True}

    async def _run():
        async with checkpointer_module.open_checkpointer() as saver:
            builder = StateGraph(dict)
            builder.add_node("noop", noop)
            builder.add_edge(START, "noop")
            builder.add_edge("noop", END)
            graph = builder.compile(checkpointer=saver)

            thread = f"s13l-test-{uuid.uuid4().hex[:8]}"
            config = {"configurable": {"thread_id": thread}}
            await graph.ainvoke({"transcript": "x"}, config)
            snapshot = await graph.aget_state(config)
            assert snapshot.values.get("seen") is True

    asyncio.run(_run())
