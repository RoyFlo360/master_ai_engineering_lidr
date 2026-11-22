"""Maintainability invariants for the runtime toggle layer (Session 12).

A toggle key with no ``Settings`` field reads as ``False`` forever, while the code
that consumes it keeps using its own default. That divergence is invisible in a
behavioural test, so it is pinned structurally here.
"""

from __future__ import annotations

from app.config import Settings
from app.runtime_config import BOOLEAN_KEYS, NUMERIC_KEYS


def test_every_boolean_toggle_has_a_settings_field() -> None:
    missing = [
        key for key in BOOLEAN_KEYS if key.upper() not in Settings.model_fields
    ]

    assert missing == [], f"toggle keys with no Settings field: {missing}"


def test_every_numeric_toggle_has_a_settings_field() -> None:
    missing = [
        key for key in NUMERIC_KEYS if key.upper() not in Settings.model_fields
    ]

    assert missing == [], f"numeric keys with no Settings field: {missing}"


def test_every_mapped_setting_is_a_bool_or_a_float() -> None:
    for key in BOOLEAN_KEYS:
        annotation = Settings.model_fields[key.upper()].annotation
        assert annotation is bool, f"{key} must map to a bool, got {annotation}"


def test_every_numeric_setting_is_a_number() -> None:
    for key in NUMERIC_KEYS:
        value = getattr(Settings(_env_file=None, DEEPSEEK_API_KEY="k"), key.upper())
        assert isinstance(value, (int, float)), f"{key} must be numeric, got {type(value)}"


def test_synthesis_is_declared_but_off() -> None:
    """The key exists for the toggle layer; the feature is not built (gotcha 89)."""
    assert "synthesis_enabled" in BOOLEAN_KEYS
    assert Settings(_env_file=None, DEEPSEEK_API_KEY="k").SYNTHESIS_ENABLED is False


def test_the_gate_and_augmentation_are_on_by_default() -> None:
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")

    assert settings.HALLUCINATION_GATE_ENABLED is True
    assert settings.AUGMENTATION_ENABLED is True
