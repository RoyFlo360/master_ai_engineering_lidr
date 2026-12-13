"""Shared fixtures.

Every test gets the same hermetic ``Settings`` instance, injected into the
modules under test through ``get_settings``. Nothing here touches the network.
"""

import os
from types import SimpleNamespace

import openai
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings, get_settings
from app.services import llm_service
from tests.factories import FakeLLM, build_settings


#: Environment variables the suite must never inherit from a developer's machine or the
#: root ``.env``. Deliberately ONE key: the service token is the only value whose presence
#: changes every route's status code, so it is the only one worth forcing. Other settings
#: have code defaults the tests assert against, and pinning them to ``""`` would break
#: their type parsing (an empty ``AGENT_MODEL`` fails the model allow-list, for instance).
_GUARDED_ENV_KEYS = ("AI_SERVICE_TOKEN",)


@pytest.fixture(autouse=True, scope="session")
def hermetic_environment():
    """Make the suite independent of the developer's root ``.env``.

    ``Settings`` declares ``env_file=<repo>/.env`` and ``extra="forbid"``, so a value in
    that file (or the shell) reaches every ``Settings()`` built at test time. The one that
    would hurt most is ``AI_SERVICE_TOKEN``: with it set, every ``TestClient(app)`` that
    enters the real app 401s on every guarded route — a confusing, environment-dependent
    failure.

    This pins the token to an EMPTY string rather than deleting it, for the whole session.
    Deleting is not enough: ``Settings`` also reads the root ``.env`` FILE, so a real token
    there would still arrive. An environment variable outranks the file, and an empty value
    makes the setting falsy — which is exactly what disables the guard.

    Tests that need a token set it explicitly on the module under test (see
    ``test_service_token.py``), which overrides this.
    """
    saved = dict(os.environ)
    for key in _GUARDED_ENV_KEYS:
        os.environ[key] = ""
    get_settings.cache_clear()
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)
        get_settings.cache_clear()


@pytest.fixture(autouse=True)
def settings_holder(monkeypatch) -> SimpleNamespace:
    """Point every module at one Settings instance, independent of the local .env.

    Assign ``settings_holder.current = build_settings(...)`` inside a test to
    exercise a different configuration.
    """
    holder = SimpleNamespace(current=build_settings())

    def current_settings() -> Settings:
        return holder.current

    monkeypatch.setattr(llm_service, "get_settings", current_settings)
    monkeypatch.setattr(main, "get_settings", current_settings)
    return holder


@pytest.fixture
def settings(settings_holder) -> Settings:
    """The settings the application code will see."""
    return settings_holder.current


@pytest.fixture
def llm(monkeypatch) -> FakeLLM:
    """Replace the OpenAI client with a recorder that never leaves the process."""
    fake = FakeLLM()
    monkeypatch.setattr(openai, "OpenAI", fake)
    return fake


@pytest.fixture
def client(settings_holder) -> TestClient:
    """A TestClient with the application's lifespan (startup/shutdown) run."""
    with TestClient(main.app) as test_client:
        yield test_client
