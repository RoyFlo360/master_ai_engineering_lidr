"""Runtime retrieval/quality toggles, backed by Redis (Session 12).

``Settings`` holds the defaults, but a toggle that needs an ``.env`` edit and a
restart cannot demonstrate "same transcript, gate on versus off" in one session.
This module stores the overrides in a Redis hash and falls back to ``Settings``
whenever Redis is unreachable — the same graceful-degradation posture as
``EstimationSemanticCache`` (gotcha 11). A read failure is never an error.
"""

from __future__ import annotations

from typing import Any

import structlog

from app.config import get_settings

log = structlog.get_logger(__name__)

HASH_KEY = "estimator:runtime_config"

#: The toggles this module exposes. Each maps to a ``Settings`` field of the same
#: name (lower-case here, upper-case there) so the default is never duplicated.
BOOLEAN_KEYS = (
    "hallucination_gate_enabled",
    "augmentation_enabled",
    "augmentation_compress",
    "augmentation_reorder",
    "synthesis_enabled",
)

#: Numeric knobs, with their bounds. An out-of-range value is a 422 at the route.
NUMERIC_KEYS = {
    "hallucination_numeric_tolerance": (0.0, 5.0),
}


def _settings_default(key: str) -> Any:
    """The ``Settings`` value backing one toggle, or ``None`` when it has none.

    ``None`` is a bug in the caller, not a value: every key in ``BOOLEAN_KEYS`` and
    ``NUMERIC_KEYS`` must have a ``Settings`` field, or the toggle silently reports
    off while the code that reads the field runs with its own default. A
    maintainability test pins the pairing.
    """
    settings = get_settings()
    return getattr(settings, key.upper(), None)


def _redis_client() -> Any:
    """A Redis client, or ``None`` when one cannot be built."""
    try:
        from redis import from_url

        settings = get_settings()
        return from_url(settings.REDIS_URL, decode_responses=True)
    except Exception:  # noqa: BLE001 - no Redis is a valid deployment
        return None


def effective_config(client: Any = None) -> dict[str, Any]:
    """The effective value of every toggle: Redis if present, else ``Settings``."""
    values: dict[str, Any] = {}
    for key in BOOLEAN_KEYS:
        values[key] = bool(_settings_default(key))
    for key in NUMERIC_KEYS:
        values[key] = _settings_default(key)

    redis = client if client is not None else _redis_client()
    if redis is not None:
        try:
            stored = redis.hgetall(HASH_KEY) or {}
        except Exception as exc:  # noqa: BLE001 - degrade to defaults, never raise
            log.warning("runtime_config_read_failed", error=str(exc)[:200])
            stored = {}

        for key in BOOLEAN_KEYS:
            if key in stored:
                values[key] = stored[key] in (True, "1", "true", "True")
        for key in NUMERIC_KEYS:
            if key in stored:
                try:
                    values[key] = float(stored[key])
                except (TypeError, ValueError):
                    pass
    return values


def update_config(changes: dict[str, Any], client: Any = None) -> dict[str, Any]:
    """Persist the given overrides, then return the effective config.

    Unknown keys and out-of-range numbers are the caller's problem to validate
    (the route raises 422); this function only writes what it is given.
    """
    redis = client if client is not None else _redis_client()
    if redis is not None:
        try:
            redis.hset(HASH_KEY, mapping={k: str(v) for k, v in changes.items()})
        except Exception as exc:  # noqa: BLE001
            log.warning("runtime_config_write_failed", error=str(exc)[:200])
    return effective_config(client)
