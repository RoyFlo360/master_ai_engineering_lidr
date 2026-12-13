"""The suite must stay unauthenticated even when a developer's `.env` has a token.

This is the hinge of the whole token change, and the failure it prevents is confusing:
`app/config.py` reads the repo-root `.env` at import (`ENV_FILE`, `env_file=ENV_FILE`), and
a `.env` with `AI_SERVICE_TOKEN=...` would make every test module that builds
`TestClient(app)` return 401 everywhere. Green today, red tomorrow, green in CI — the worst
kind of failure to debug.

The fix is a session-scoped autouse fixture in `tests/conftest.py` that pins the leaky
environment keys to an EMPTY string and clears the cached settings singleton.

The important detail, pinned below: **deleting** the key is not enough. `Settings` also
reads the root `.env` file, so a token there would still arrive. An environment variable
outranks the file, and an empty value makes the setting falsy — which is what disables the
guard.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings, get_settings


def test_the_environment_does_not_carry_a_usable_token() -> None:
    """Whatever the developer's shell or `.env` says, the suite sees no usable token."""
    assert not os.environ.get("AI_SERVICE_TOKEN")


def test_the_cached_settings_have_no_token() -> None:
    assert not get_settings().AI_SERVICE_TOKEN


def test_the_file_alone_would_otherwise_supply_the_token(tmp_path: Path, monkeypatch) -> None:
    """Control: without an override the token IS read, so the next test is meaningful.

    The session fixture pins ``AI_SERVICE_TOKEN`` to an empty string, and an environment
    variable outranks the file — so this test has to remove it to observe the file at all.
    That is exactly the mechanism being demonstrated.
    """
    monkeypatch.delenv("AI_SERVICE_TOKEN", raising=False)
    env_file = tmp_path / "hostile.env"
    env_file.write_text(
        "LLM_PROVIDER=deepseek\nDEEPSEEK_API_KEY=k\nAI_SERVICE_TOKEN=from-file\n",
        encoding="utf-8",
    )
    assert Settings(_env_file=str(env_file)).AI_SERVICE_TOKEN == "from-file"


def test_an_empty_env_var_overrides_a_token_in_the_env_file(tmp_path: Path) -> None:
    """The mechanism the fixture relies on, pinned on its own.

    If this ever stops holding, the isolation fixture silently stops working and the suite
    becomes environment-dependent again.
    """
    env_file = tmp_path / "hostile.env"
    env_file.write_text(
        "LLM_PROVIDER=deepseek\nDEEPSEEK_API_KEY=k\nAI_SERVICE_TOKEN=from-file\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=str(env_file), AI_SERVICE_TOKEN="")
    assert not settings.AI_SERVICE_TOKEN


def test_a_real_app_serves_its_routes_without_a_token() -> None:
    """The concrete symptom: a guarded route must answer, not 401, inside the suite."""
    from app.main import app

    # /api/v1/usage touches no provider and no database; it is the cheapest guarded route.
    assert TestClient(app).get("/api/v1/usage").status_code == 200


def test_health_is_reachable_inside_the_suite() -> None:
    from app.main import app

    assert TestClient(app).get("/health").status_code == 200
