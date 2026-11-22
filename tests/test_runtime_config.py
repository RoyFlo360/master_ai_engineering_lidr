"""Tests for the runtime toggle layer (Session 12).

Resolution order is the decision table: a Redis value wins, an absent Redis key
falls back to ``Settings``, and an unreachable Redis degrades to ``Settings``
without raising.
"""

from __future__ import annotations

import pytest

from app.runtime_config import BOOLEAN_KEYS, HASH_KEY, effective_config, update_config


class FakeRedis:
    def __init__(self, stored: dict | None = None, *, raise_on_read: bool = False) -> None:
        self._stored = dict(stored or {})
        self._raise = raise_on_read
        self.writes: list[dict] = []

    def hgetall(self, key: str) -> dict:
        if self._raise:
            raise ConnectionError("redis down")
        assert key == HASH_KEY
        return dict(self._stored)

    def hset(self, key: str, *, mapping: dict) -> None:
        assert key == HASH_KEY
        self.writes.append(dict(mapping))
        self._stored.update(mapping)


# --- resolution order ------------------------------------------------------


def test_absent_redis_returns_the_settings_defaults(client_defaults=None) -> None:
    config = effective_config(FakeRedis())

    assert set(config) >= set(BOOLEAN_KEYS)


def test_a_stored_boolean_overrides_the_default() -> None:
    config = effective_config(FakeRedis({"hallucination_gate_enabled": "false"}))

    assert config["hallucination_gate_enabled"] is False


def test_a_stored_numeric_knob_overrides_the_default() -> None:
    config = effective_config(FakeRedis({"hallucination_numeric_tolerance": "0.25"}))

    assert config["hallucination_numeric_tolerance"] == pytest.approx(0.25)


def test_an_unreachable_redis_degrades_to_defaults_without_raising() -> None:
    config = effective_config(FakeRedis(raise_on_read=True))

    assert set(config) >= set(BOOLEAN_KEYS)


def test_no_redis_client_at_all_returns_defaults() -> None:
    config = effective_config(_NoClient())

    assert set(config) >= set(BOOLEAN_KEYS)


class _NoClient:
    def __bool__(self) -> bool:  # pragma: no cover - defensive
        return False


# --- writes ---------------------------------------------------------------


def test_update_then_read_returns_the_stored_value() -> None:
    redis = FakeRedis()

    update_config({"hallucination_gate_enabled": False}, redis)
    config = effective_config(redis)

    assert config["hallucination_gate_enabled"] is False
