"""Liveness and readiness probes (spec 031, Track B1).

Two probes, two questions:

``GET /health``       **liveness** — "is the process up?". Touches nothing: no database,
    no Redis, and above all no LLM. It is what Docker's HEALTHCHECK and compose's
    ``depends_on: service_healthy`` call, so anything it did would be billed constantly.

``GET /health/ready`` **readiness** — "can this process actually serve a request?". Checks
    the dependencies the service cannot work without (the vector database and Redis) and
    returns **503** when one is down, so an orchestrator can pull the instance out of
    rotation instead of routing traffic into a guaranteed failure.

The readiness probe still does NOT call the LLM. A model call costs money and takes
seconds; a probe that did it would turn a rate-limited provider into a self-inflicted
outage.

Both paths are exempt from the ``X-Service-Token`` middleware: a container healthcheck and
a platform probe cannot carry a secret.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import health


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(health.router)
    return TestClient(app)


def test_liveness_touches_nothing(monkeypatch) -> None:
    """Liveness must not probe a dependency; make both seams explode if they are called."""
    monkeypatch.setattr(
        health, "_check_vector_db", _raise("liveness must not touch the database")
    )
    monkeypatch.setattr(health, "_check_redis", _raise("liveness must not touch redis"))
    assert _client().get("/health").status_code == 200


def test_readiness_is_200_when_every_dependency_answers(monkeypatch) -> None:
    monkeypatch.setattr(health, "_check_vector_db", _ok)
    monkeypatch.setattr(health, "_check_redis", _ok)
    response = _client().get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["vector_db"] == {"ok": True, "detail": "ok"}
    assert body["checks"]["redis"] == {"ok": True, "detail": "ok"}


def test_readiness_is_503_and_names_the_broken_dependency(monkeypatch) -> None:
    monkeypatch.setattr(health, "_check_vector_db", _fail)
    monkeypatch.setattr(health, "_check_redis", _ok)
    response = _client().get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["vector_db"]["ok"] is False
    assert body["checks"]["redis"]["ok"] is True


def test_readiness_reports_a_redis_outage_too(monkeypatch) -> None:
    monkeypatch.setattr(health, "_check_vector_db", _ok)
    monkeypatch.setattr(health, "_check_redis", _fail)
    body = _client().get("/health/ready").json()
    assert body["status"] == "not_ready"
    assert body["checks"]["redis"]["ok"] is False


# --------------------------------------------------------------------------- #
# Exemption from the token guard                                            #
# --------------------------------------------------------------------------- #
def test_readiness_needs_no_service_token(monkeypatch) -> None:
    """A platform probe cannot present a credential, so the path must be exempt."""
    monkeypatch.setattr(health, "_check_vector_db", _ok)
    monkeypatch.setattr(health, "_check_redis", _ok)

    from app.middleware.service_token import EXEMPT_PATHS

    assert "/health/ready" in EXEMPT_PATHS
    assert "/health" in EXEMPT_PATHS


# --------------------------------------------------------------------------- #
# Helpers — no network, no sleep                                            #
# --------------------------------------------------------------------------- #
async def _ok() -> tuple[bool, str]:
    return True, "ok"


async def _fail() -> tuple[bool, str]:
    return False, "ConnectionError"


def _raise(message: str):
    async def _boom() -> tuple[bool, str]:
        raise AssertionError(message)

    return _boom
