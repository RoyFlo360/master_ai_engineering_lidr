"""The service-to-service token (spec 031, Track A2).

One shared secret, ``X-Service-Token``, enforced as **middleware** so it covers every
route — including the ones that predate any auth thinking and the mutating
``PUT /api/v1/config/retrieval``.

Three decisions worth pinning:

* **Middleware, not per-router ``Depends``.** With ``Depends`` you protect the endpoints
  you remember to protect. This is the layer that cannot be forgotten.
* **A blank token DISABLES the guard.** The opposite of "on by default" — it wraps the
  whole app, so defaulting it on would break the suite and every local ``uv run uvicorn``
  the moment it shipped.
* **``/health`` and the docs stay exempt.** A Docker healthcheck cannot carry a secret.

The suite must ALSO be safe when a developer has a real token in ``.env``: that is what
``tests/test_conftest_isolation.py`` pins.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.middleware.service_token import (
    EXEMPT_PATHS,
    SERVICE_TOKEN_HEADER,
    service_token_middleware,
)


def _app() -> FastAPI:
    """A minimal app with the middleware — no lifespan, no graphs, no dependencies."""
    app = FastAPI()
    app.middleware("http")(service_token_middleware)

    @app.get("/health")
    async def health() -> dict:
        return {"status": "healthy"}

    @app.get("/openapi.json")
    async def schema() -> dict:  # shadows the real one; only the path matters here
        return {}

    @app.get("/docs")
    async def docs() -> dict:
        return {}

    @app.get("/api/v1/usage")
    async def usage() -> dict:
        return {"total_tokens": 0}

    @app.put("/api/v1/config/retrieval")
    async def config() -> dict:
        return {}

    return app


@pytest.fixture
def secured(monkeypatch):
    """A client whose app sees a configured token."""
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", AI_SERVICE_TOKEN="s3cret")
    monkeypatch.setattr("app.middleware.service_token.get_settings", lambda: settings)
    return TestClient(_app())


@pytest.fixture
def open_client(monkeypatch):
    """A client whose app sees NO token, so the guard is off."""
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    monkeypatch.setattr("app.middleware.service_token.get_settings", lambda: settings)
    return TestClient(_app())


# --------------------------------------------------------------------------- #
# The exemptions — a healthcheck cannot carry a secret                       #
# --------------------------------------------------------------------------- #
def test_health_stays_open_so_the_healthcheck_works(secured) -> None:
    """If /health falls behind the token, the container never becomes healthy."""
    response = secured.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_the_docs_stay_open(secured) -> None:
    assert secured.get("/docs").status_code == 200
    assert secured.get("/openapi.json").status_code == 200


def test_the_probes_and_the_docs_are_the_only_exemptions() -> None:
    """A healthcheck cannot carry a secret; a business route must."""
    # The probes and docs must be exempt...
    assert {"/health", "/health/ready", "/docs", "/redoc", "/openapi.json"} <= EXEMPT_PATHS
    # ...and the routes that do real work must not be.
    for guarded in ("/api/v1/usage", "/api/v1/config/retrieval", "/v1/estimate/supervisor"):
        assert guarded not in EXEMPT_PATHS


# --------------------------------------------------------------------------- #
# The guard — every other route needs the header                             #
# --------------------------------------------------------------------------- #
def test_a_request_without_a_token_is_rejected(secured) -> None:
    response = secured.get("/api/v1/usage")
    assert response.status_code == 401
    body = response.json()
    assert body["detail"]["reason"] == "invalid_service_token"


def test_a_request_with_a_wrong_token_is_rejected(secured) -> None:
    response = secured.get("/api/v1/usage", headers={SERVICE_TOKEN_HEADER: "nope"})
    assert response.status_code == 401


def test_the_guard_covers_routes_that_had_no_auth_before(secured) -> None:
    """The whole point of middleware: the mutating config route is covered for free."""
    for method, path in (
        ("get", "/api/v1/usage"),
        ("put", "/api/v1/config/retrieval"),
    ):
        assert getattr(secured, method)(path).status_code == 401, path


def test_a_valid_token_passes_through(secured) -> None:
    response = secured.get("/api/v1/usage", headers={SERVICE_TOKEN_HEADER: "s3cret"})
    assert response.status_code == 200


def test_a_rejected_response_never_echoes_the_expected_value(secured) -> None:
    response = secured.get("/api/v1/usage", headers={SERVICE_TOKEN_HEADER: "wrong"})
    assert "s3cret" not in response.text


def test_the_rejection_carries_a_www_authenticate_hint(secured) -> None:
    response = secured.get("/api/v1/usage")
    assert response.headers.get("WWW-Authenticate") == SERVICE_TOKEN_HEADER


# --------------------------------------------------------------------------- #
# A blank token disables the guard                                           #
# --------------------------------------------------------------------------- #
def test_unset_token_disables_the_guard(open_client) -> None:
    """Local development and the suite land here: no token configured, nothing checked."""
    assert open_client.get("/api/v1/usage").status_code == 200
    assert open_client.get("/health").status_code == 200


# --------------------------------------------------------------------------- #
# CORS preflight never carries custom headers                                #
# --------------------------------------------------------------------------- #
def test_options_is_never_rejected(secured) -> None:
    response = secured.options("/api/v1/usage")
    assert response.status_code != 401


# --------------------------------------------------------------------------- #
# The setting exists, defaults to None, and forbids nothing else              #
# --------------------------------------------------------------------------- #
def test_the_setting_is_blank_by_default() -> None:
    """The declared default is ``None``; the session fixture may pin it to ``""``.

    Either way the guard reads it for TRUTHINESS, so the contract to pin is "blank by
    default", not an identity check on ``None``.
    """
    from app.config import Settings as _Settings

    assert _Settings.model_fields["AI_SERVICE_TOKEN"].default is None
    assert not Settings(_env_file=None, DEEPSEEK_API_KEY="k", AI_SERVICE_TOKEN="").AI_SERVICE_TOKEN


def test_the_setting_reads_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "from-env")
    get_settings.cache_clear()
    try:
        assert Settings(_env_file=None, DEEPSEEK_API_KEY="k").AI_SERVICE_TOKEN == "from-env"
    finally:
        get_settings.cache_clear()
