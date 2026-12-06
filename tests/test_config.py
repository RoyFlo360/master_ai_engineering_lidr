"""Tests for settings loading and provider credential resolution."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import DEFAULT_FALLBACK_MODEL, ENV_FILE, Settings
from app.services.llm_wrapper import MODEL_COSTS
from tests.factories import build_settings


def test_env_file_is_resolved_from_the_project_root():
    """Regression: env_file was '../.env', which resolves against the CWD.

    Started from the project root that path pointed outside the project, so the
    real .env was silently ignored and settings fell back to class defaults.
    """
    project_root = Path(__file__).resolve().parent.parent

    assert ENV_FILE.is_absolute()
    assert ENV_FILE == project_root / ".env"
    assert Settings.model_config["env_file"] == ENV_FILE


def test_settings_are_loaded_from_environment_variables(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("LLM_MODEL", "deepseek-v4-pro")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "key-from-environment")

    settings = Settings(_env_file=None)

    assert settings.LLM_PROVIDER == "deepseek"
    assert settings.LLM_MODEL == "deepseek-v4-pro"
    assert settings.llm_api_key == "key-from-environment"


def test_defaults_target_the_deepseek_provider(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)

    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="test-key")

    assert settings.LLM_PROVIDER == "deepseek"
    assert settings.LLM_MODEL == "deepseek-flash"


def test_deepseek_key_takes_precedence_over_the_legacy_openai_slot():
    settings = build_settings(DEEPSEEK_API_KEY="dedicated-key", OPENAI_API_KEY="legacy-key")

    assert settings.llm_api_key == "dedicated-key"


def test_legacy_openai_slot_is_still_accepted_for_deepseek():
    """DeepSeek is consumed through the OpenAI-compatible API."""
    settings = build_settings(DEEPSEEK_API_KEY=None, OPENAI_API_KEY="legacy-key")

    assert settings.llm_api_key == "legacy-key"


def test_anthropic_provider_uses_the_anthropic_key():
    settings = build_settings(
        LLM_PROVIDER="anthropic", LLM_MODEL="claude-sonnet", ANTHROPIC_API_KEY="anthropic-key"
    )

    assert settings.llm_api_key == "anthropic-key"


def test_provider_without_any_key_is_rejected():
    with pytest.raises(ValidationError, match="No API key configured"):
        build_settings(DEEPSEEK_API_KEY=None, OPENAI_API_KEY=None)


def test_anthropic_without_a_key_is_rejected():
    with pytest.raises(ValidationError, match="No API key configured"):
        build_settings(LLM_PROVIDER="anthropic")


def test_unknown_provider_is_rejected():
    """LLM_PROVIDER only accepts providers the service can actually call."""
    with pytest.raises(ValidationError):
        build_settings(LLM_PROVIDER="openai", LLM_MODEL="gpt-4o-mini")


# --- the fallback deployment has one home ----------------------------------


def test_the_fallback_default_is_the_openai_mini_model():
    assert DEFAULT_FALLBACK_MODEL == "gpt-4o-mini"


def test_settings_take_the_fallback_from_the_shared_constant():
    """One literal: a second copy is what let the UI claim a model the API unused."""
    assert Settings.model_fields["FALLBACK_MODEL"].default == DEFAULT_FALLBACK_MODEL


def test_the_fallback_model_is_priced():
    """An unpriced model reports $0 per call, so the fallback must be in the table."""
    assert DEFAULT_FALLBACK_MODEL in MODEL_COSTS


@pytest.mark.parametrize(
    "client_name", ["streamlit_app_loader.py", "streamlit_app.py"]
)
def test_each_streamlit_client_shows_the_shared_fallback_default(client_name: str):
    """Read the sources, do not import them: both render widgets at import time.

    The sidebar label must come from ``DEFAULT_FALLBACK_MODEL``, not from a local
    string literal — the two drifted once and the UI advertised an unused model.
    """
    source = (Path(__file__).resolve().parent.parent / client_name).read_text(
        encoding="utf-8"
    )

    assert 'getenv("FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL)' in source
    assert "claude-haiku" not in source
    assert "from app.config import DEFAULT_FALLBACK_MODEL" in source


def test_the_structure_effort_mapping_is_a_dict_by_default():
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    assert settings.GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY == {
        "low": "low",
        "medium": "medium",
        "high": "high",
    }


def test_the_structure_effort_mapping_accepts_json_from_the_environment(monkeypatch):
    """The documented ``.env`` knob must work: env values are JSON-decoded."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY", '{"high":"low"}')
    settings = Settings(_env_file=None)
    assert settings.GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY == {"high": "low"}


def test_the_structure_effort_mapping_accepts_a_json_kwarg():
    """Init kwargs are NOT decoded by pydantic-settings, so the validator handles them.

    ``tests/factories.build_settings`` and many tests construct ``Settings`` with
    kwargs; a JSON string there would otherwise raise ``dict_type``.
    """
    settings = Settings(
        _env_file=None,
        DEEPSEEK_API_KEY="k",
        GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY='{"high":"low"}',
    )
    assert settings.GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY == {"high": "low"}


def test_a_malformed_structure_effort_mapping_fails_loudly(monkeypatch):
    """A typo must crash startup, not silently fall back to the default mapping."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY", "not-json")
    with pytest.raises(Exception):
        Settings(_env_file=None)