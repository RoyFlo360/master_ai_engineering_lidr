"""Logfire configuration never breaks startup (Session 13, Level 2)."""

from __future__ import annotations

from app.domain.graph import observability


def test_configure_logfire_never_raises_and_returns_a_bool() -> None:
    # No token is set, so this configures locally / no-ops; it must not raise.
    result = observability.configure_logfire()
    assert isinstance(result, bool)
