"""Argument-parsing and no-key behaviour for the Session-12 agent CLI.

No network, no API call: ``--help`` and the missing-key path are the only things a
hermetic test can honestly check.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "run_agent_s12.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_agent_s12", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_help_exits_zero(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _load().build_parser().parse_args(["--help"])

    assert excinfo.value.code == 0


def test_defaults_come_from_settings() -> None:
    args = _load().build_parser().parse_args(["some.txt"])

    from app.config import Settings

    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    assert args.model == settings.AGENT_MODEL
    assert args.max_iterations == settings.AGENT_MAX_ITERATIONS


def test_without_a_key_the_cli_exits_one(tmp_path, monkeypatch, capsys) -> None:
    module = _load()
    transcript = tmp_path / "t.txt"
    transcript.write_text("A meeting transcript about a mobile app. " * 4, encoding="utf-8")

    monkeypatch.setattr(module, "get_async_openai_client", lambda: None)

    exit_code = module.main([str(transcript)])

    assert exit_code == 1
    assert "OPENAI_API_KEY" in capsys.readouterr().err
