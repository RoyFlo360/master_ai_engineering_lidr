"""The graph CLI (``scripts/run_graph_s13.py``) — argparse only.

No network, no LLM: ``--help`` and the default transcript resolution are the only
things a hermetic test can honestly check.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "run_graph_s13.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_graph_s13", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        _load().build_parser().parse_args(["--help"])
    assert excinfo.value.code == 0


def test_defaults_use_a_memory_free_postgres_path() -> None:
    args = _load().build_parser().parse_args([])
    assert args.memory is False
    assert args.stub is False
    assert args.no_export is False
