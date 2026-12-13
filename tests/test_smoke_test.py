"""The smoke script (spec 031, Track B4): its FREE default path is what matters.

The script's whole job is to be runnable against a live stack without spending money. The
risk it must not have is a default path that quietly reaches a provider. These tests pin:

* the parser accepts the documented flags;
* ``--with-estimate`` is OFF by default;
* with no flag, the end-to-end check is reported SKIPPED, never attempted;
* the failure classification (unreachable vs answered) is honest.

No network: every URL is monkeypatched.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "scripts" / "smoke_test.py"


@pytest.fixture(scope="module")
def smoke():
    assert SMOKE.is_file(), "missing scripts/smoke_test.py"
    spec = importlib.util.spec_from_file_location("_smoke_test", SMOKE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


# --------------------------------------------------------------------------- #
# The parser — the documented flags exist, and the billed one is opt-in       #
# --------------------------------------------------------------------------- #
def test_with_estimate_is_false_without_the_flag(smoke, monkeypatch) -> None:
    """``main`` must classify the end-to-end check as skipped when the flag is absent."""
    attempted: list[str] = []

    def _boom(*_a, **_k):
        attempted.append("network")
        raise AssertionError("the free path must not make a network call")

    # Neutralise every check so only classification is exercised, then restore the one
    # under test to prove it is NOT called.
    monkeypatch.setattr(smoke, "check_ui", lambda r, u: None)
    monkeypatch.setattr(smoke, "check_ui_health", lambda r, u: None)
    monkeypatch.setattr(smoke, "check_boundary", lambda r, u: None)
    monkeypatch.setattr(smoke, "check_internal_api", lambda r, u: r.ok("api", "fake"))
    monkeypatch.setattr(smoke, "check_the_door", lambda r, u: r.ok("door", "fake"))
    monkeypatch.setattr(smoke, "check_end_to_end", lambda *a, **k: _boom())

    exit_code = smoke.main(["--base-url", "http://ui", "--ai-url", "http://api"])
    assert exit_code == 0
    assert attempted == [], "the end-to-end check ran without --with-estimate"


def test_with_estimate_runs_the_end_to_end_check(smoke, monkeypatch) -> None:
    called: list[bool] = []
    monkeypatch.setattr(smoke, "check_ui", lambda r, u: None)
    monkeypatch.setattr(smoke, "check_ui_health", lambda r, u: None)
    monkeypatch.setattr(smoke, "check_boundary", lambda r, u: None)
    monkeypatch.setattr(smoke, "check_internal_api", lambda r, u: r.ok("api", "fake"))
    monkeypatch.setattr(smoke, "check_the_door", lambda r, u: r.ok("door", "fake"))
    monkeypatch.setattr(smoke, "check_end_to_end", lambda *a, **k: called.append(True))

    assert smoke.main(["--with-estimate"]) == 0
    assert called == [True]


# --------------------------------------------------------------------------- #
# The boundary check — unreachable is a PASS, answered is a FAIL              #
# --------------------------------------------------------------------------- #
def test_an_unreachable_host_port_is_a_pass(smoke, monkeypatch) -> None:
    def _refuse(url, timeout=3.0):
        raise ConnectionRefusedError(111, "Connection refused")

    monkeypatch.setattr(smoke, "_inside_container", lambda: False)
    monkeypatch.setattr(smoke, "_get", _refuse)
    results = smoke.Results()
    import urllib.error

    monkeypatch.setattr(
        smoke, "_get", lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("no route"))
    )
    smoke.check_boundary(results, "http://localhost:8000")
    assert results.passed == 1 and results.failed == 0


def test_a_reachable_host_port_is_a_failure(smoke, monkeypatch) -> None:
    monkeypatch.setattr(smoke, "_inside_container", lambda: False)
    monkeypatch.setattr(smoke, "_get", lambda *a, **k: (200, b"healthy"))
    results = smoke.Results()
    smoke.check_boundary(results, "http://localhost:8000")
    assert results.failed == 1 and results.passed == 0


def test_the_boundary_is_skipped_when_run_from_inside_a_container(smoke, monkeypatch) -> None:
    """Inside the network `localhost:8000` IS the API, so the check cannot be evaluated.

    Reporting PASS would be a false positive; reporting FAIL is what happened on the first
    live run, and it accused a healthy stack of leaking a port. SKIP is the honest answer.
    """
    monkeypatch.setattr(smoke, "_inside_container", lambda: True)
    monkeypatch.setattr(smoke, "_get", lambda *a, **k: (200, b"healthy"))
    results = smoke.Results()
    smoke.check_boundary(results, "http://localhost:8000")
    assert results.skipped == 1 and results.failed == 0 and results.passed == 0


# --------------------------------------------------------------------------- #
# The door check — 401 passes, 200 is a SKIP (no token configured)            #
# --------------------------------------------------------------------------- #
def test_a_401_passes_the_door_check(smoke, monkeypatch) -> None:
    monkeypatch.setattr(smoke, "_get", lambda *a, **k: (401, b""))
    results = smoke.Results()
    smoke.check_the_door(results, "http://api:8000")
    assert results.passed == 1


def test_a_200_is_reported_as_skipped_not_passed(smoke, monkeypatch) -> None:
    """No token configured means no protection — reporting PASS would overclaim."""
    monkeypatch.setattr(smoke, "_get", lambda *a, **k: (200, b"{}"))
    results = smoke.Results()
    smoke.check_the_door(results, "http://api:8000")
    assert results.skipped == 1 and results.passed == 0


# --------------------------------------------------------------------------- #
# The transcript clears the endpoints' floor                                 #
# --------------------------------------------------------------------------- #
def test_the_sample_transcript_clears_the_100_char_floor(smoke) -> None:
    assert len(smoke.SAMPLE_TRANSCRIPT) >= 100
