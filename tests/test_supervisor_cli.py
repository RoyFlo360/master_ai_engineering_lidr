"""The supervisor CLI (``scripts/run_supervisor_s14.py``) — argparse + decision shaping.

No network, no LLM: `--help`, the flag defaults, and the resume payload for each verb are
what a hermetic test can honestly check.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "run_supervisor_s14.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_supervisor_s14", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        _load().build_parser().parse_args(["--help"])
    assert excinfo.value.code == 0


def test_the_defaults_are_a_postgres_run_that_approves() -> None:
    args = _load().build_parser().parse_args([])
    assert args.memory is False
    assert args.decision == "approve"
    assert args.no_export is False


def test_the_flags_are_accepted() -> None:
    args = _load().build_parser().parse_args(
        ["--transcript", "t.txt", "--estimation-id", "e1", "--decision", "reject", "--memory"]
    )
    assert args.transcript == "t.txt"
    assert args.estimation_id == "e1"
    assert args.decision == "reject"
    assert args.memory is True


def test_an_unknown_decision_is_refused_by_argparse() -> None:
    with pytest.raises(SystemExit):
        _load().build_parser().parse_args(["--decision", "maybe"])


def test_the_resume_payload_maps_each_verb() -> None:
    module = _load()
    assert module.resume_payload("approve") == {"decision": "approve"}
    assert module.resume_payload("reject") == {"decision": "reject"}
    assert module.resume_payload("adjust", overrides={"total_hours": 10}) == {
        "decision": "adjust",
        "estimate_overrides": {"total_hours": 10},
    }


# --------------------------------------------------------------------------- #
# --scripted: the automated e2e that mocks the HUMAN, not the assertions      #
# --------------------------------------------------------------------------- #
def test_scripted_is_a_flag_and_off_by_default() -> None:
    args = _load().build_parser().parse_args([])
    assert args.scripted is False


def test_scripted_runs_a_full_pause_then_resume_without_a_key(monkeypatch, tmp_path) -> None:
    """The committed `automated-mocked-test-{date}` artifact: no network, no key.

    The HUMAN is mocked (a fixed `approve`), not the graph: the real router, privilege
    checks, gate and reducers all run.
    """
    module = _load()
    state, meta = asyncio.run(module.run_scripted(estimation_id="mocked"))
    assert state["status"] in {"validated", "rejected", "needs_review"}
    assert state["routing_history"], "the router must have decided something"
    # The gate ran: either it paused and was auto-approved, or it never tripped.
    assert meta["scripted"] is True
    text = module.render(state, meta)
    assert "SUPERVISOR FLOW" in text
    assert "ROUTING" in text