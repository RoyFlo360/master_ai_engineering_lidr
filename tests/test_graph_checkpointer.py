"""The Postgres checkpointer wiring (Session 13, Level 2)."""

from __future__ import annotations

from app.config import Settings
from app.domain.graph.checkpointer import is_postgres, saver_conninfo


def _settings(url: str) -> Settings:
    return Settings(_env_file=None, DEEPSEEK_API_KEY="k", DATABASE_URL=url)


def test_saver_conninfo_strips_psycopg() -> None:
    settings = _settings("postgresql+psycopg://u:p@host:5432/db")
    assert saver_conninfo(settings) == "postgresql://u:p@host:5432/db"


def test_saver_conninfo_strips_asyncpg() -> None:
    settings = _settings("postgresql+asyncpg://u:p@host:5432/db")
    assert saver_conninfo(settings) == "postgresql://u:p@host:5432/db"


def test_saver_conninfo_leaves_a_plain_url_untouched() -> None:
    settings = _settings("postgresql://u:p@host:5432/db")
    assert saver_conninfo(settings) == "postgresql://u:p@host:5432/db"


def test_is_postgres() -> None:
    assert is_postgres("postgresql://u:p@h/db")
    assert is_postgres("postgresql+psycopg://u:p@h/db")
    assert not is_postgres("sqlite:///var/estimator.db")
