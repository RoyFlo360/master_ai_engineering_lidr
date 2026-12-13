"""The Track 0 failure-mode fixtures, pinned (both halves of every lesson).

`exercises/session-14/failure_modes/` holds three minimal reproductions of what breaks
when you first wire a supervisor with a human gate. They are teaching artifacts, so they
need a guard of their own: a fixture that silently loses its defect teaches nothing, and
one that drifts from the real code teaches something false.

Each test asserts BOTH halves:

    the broken path still exhibits the defect
    the fixed path does not

No network, no key, no database. The third demo drives a real LangGraph on a MemorySaver.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / "exercises" / "session-14" / "failure_modes"


def _load(stem: str):
    """Load a demo module from the kit without making the kit a package."""
    path = FIXTURES / f"{stem}.py"
    assert path.is_file(), f"missing failure-mode fixture: {path}"
    spec = importlib.util.spec_from_file_location(f"_s14_fm_{stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_all_three_fixtures_and_their_readme_are_present() -> None:
    expected = {"routing_no_converge.py", "state_clobber.py", "interrupt_no_resume.py"}
    present = {p.name for p in FIXTURES.glob("*.py")}
    assert expected <= present
    assert (FIXTURES / "README.md").is_file()


# --------------------------------------------------------------------------- #
# #1 routing_no_converge — output-based "done" loops, dispatch-based stops     #
# --------------------------------------------------------------------------- #
def test_the_broken_router_only_stops_at_the_budget() -> None:
    mod = _load("routing_no_converge")
    no_precedent = {"requirements": [], "budget_matches": [], "estimate": None}
    steps, reason = mod.run(mod.broken_next, no_precedent)
    assert reason == "limit"
    assert steps == mod.MAX_STEPS


def test_the_fixed_router_converges_on_the_same_state() -> None:
    mod = _load("routing_no_converge")
    no_precedent = {"requirements": [], "budget_matches": [], "estimate": None}
    steps, reason = mod.run(mod.fixed_next, no_precedent)
    assert reason == "decision"
    assert steps <= mod.MAX_STEPS


def test_an_agent_that_ran_and_found_nothing_counts_as_done() -> None:
    """The specific regression: an empty search must not look like a missing one."""
    mod = _load("routing_no_converge")
    history = [{"step": 1, "next_agent": "requirements_extractor"},
               {"step": 2, "next_agent": "budget_searcher"}]
    assert mod.fixed_next({"requirements": [{"n": 1}], "budget_matches": [],
                           "estimate": None, "routing_history": history}) == "estimate_generator"


# --------------------------------------------------------------------------- #
# #2 state_clobber — a channel with no reducer loses the concurrent write      #
# --------------------------------------------------------------------------- #
def test_the_broken_state_cannot_hold_two_parallel_writes() -> None:
    mod = _load("state_clobber")
    with pytest.raises(Exception):
        mod.run(mod.PlainState)


def test_the_fixed_state_keeps_both_rows() -> None:
    mod = _load("state_clobber")
    rows = mod.run(mod.AccumulatingState)
    assert len(rows) == 2
    assert {row["agent"] for row in rows} == {"a", "b"}


# --------------------------------------------------------------------------- #
# #3 interrupt_no_resume — one thread id for start and resume                 #
# --------------------------------------------------------------------------- #
def test_the_shared_thread_id_resumes_the_paused_run() -> None:
    mod = _load("interrupt_no_resume")
    report = asyncio.run(mod.run("e1"))
    assert report["resumed"] is True
    assert report["decided"] is True
    assert report["value"] == 1


def test_a_fresh_thread_id_orphans_the_pause() -> None:
    """The defect, reproduced: a different id on resume finds no checkpoint."""
    mod = _load("interrupt_no_resume")
    report = asyncio.run(mod.run("e1", broken=True))
    assert report["resumed"] is False


def test_the_thread_prefix_matches_the_production_router() -> None:
    """The kit must teach the SAME prefix the router uses, or it drifts."""
    mod = _load("interrupt_no_resume")
    assert mod.thread_id_for("abc") == "s14:abc"
    from app.routers.estimate_supervisor import thread_id_for as real_thread_id

    assert real_thread_id("abc") == mod.thread_id_for("abc")
