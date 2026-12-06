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


# --- the live flow (Track L, L6) -------------------------------------------


def test_the_live_flags_exist_and_default_off() -> None:
    args = _load().build_parser().parse_args([])
    assert args.live is False
    assert args.decision == "approve"
    assert args.proposal is False


def test_the_live_flags_are_accepted() -> None:
    args = _load().build_parser().parse_args(
        ["--live", "--decision", "reject", "--proposal"]
    )
    assert args.live is True
    assert args.decision == "reject"
    assert args.proposal is True


def test_a_gate_one_resume_approves_the_structure() -> None:
    module = _load()
    assert module.resume_decision_for("structure_review", "approve") == {"approved": True}
    assert module.resume_decision_for("structure_review", "reject") == {"approved": False}


def test_a_gate_two_resume_carries_the_decision_and_the_proposal_flag() -> None:
    module = _load()
    assert module.resume_decision_for("final_review", "approve", want_proposal=True) == {
        "validated": True,
        "want_proposal": True,
    }
    assert module.resume_decision_for("final_review", "reject") == {
        "validated": False,
        "want_proposal": False,
    }


def test_an_unknown_gate_is_refused_rather_than_guessed() -> None:
    module = _load()
    with pytest.raises(ValueError):
        module.resume_decision_for("mystery_gate", "approve")


def test_the_live_bundle_uses_the_live_writer(tmp_path) -> None:
    """A --live run must leave the same five artifacts as the sixth tab."""
    module = _load()
    state = {
        "estimation_id": "e1",
        "status": "validated",
        "estimate": {"modules": [{"name": "Auth", "tasks": [{"name": "Login", "estimated_hours": 8}]}],
                     "total_hours": 8, "confidence": "high"},
        "events": [{"node": "classifier_agent", "label": "complexity", "message": "high"}],
    }
    run_dir = module._export_live_bundle(state, tmp_path, decisions=[{"gate": "final_review"}])
    assert sorted(p.name for p in run_dir.iterdir()) == [
        "checkpoint.txt",
        "estimate.md",
        "logs.txt",
        "run_state.json",
        "trace.jsonl",
    ]
    assert "Login" in (run_dir / "estimate.md").read_text(encoding="utf-8")