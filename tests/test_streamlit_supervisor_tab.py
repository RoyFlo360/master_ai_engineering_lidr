"""The supervisor tab's pure helpers and error mapping (spec 030, Level 2 UI).

The tab is a CLIENT of `/v1/estimate/supervisor`: it starts a run, renders the routing
history and the audit trail, shows the review card, and resumes with the three typed
decisions. It recomputes nothing.
"""

from __future__ import annotations

import streamlit_supervisor_tab as tab


def _paused() -> dict:
    return {
        "estimation_id": "e1",
        "state": "paused",
        "status": "awaiting_human_review",
        "pending_review": {
            "gate": "low_confidence_review",
            "estimation_id": "e1",
            "reasons": ["confidence 0.35 is below the 0.60 threshold"],
            "confidence": 0.35,
            "threshold": 0.6,
            "estimate": {"modules": [], "total_hours": 40},
            "validation": {"ok": False},
        },
        "confidence": 0.35,
        "estimate": {"modules": [], "total_hours": 40},
        "requirements": ["a", "b"],
        "components": [{"name": "Billing", "category": "backend"}],
        "budget_matches": [],
        "validation": {"ok": False},
        "routing_history": [
            {"step": 0, "next_agent": "requirements_extractor", "reason": "read it",
             "source": "llm", "decision_confidence": "medium"},
        ],
        "agent_contributions": [
            {"step": 0, "agent": "requirements_extractor", "action": "extract_requirements",
             "tool": None, "outcome": "ok", "summary": "2 requirements", "args_digest": None,
             "duration_ms": 12},
        ],
        "privilege_violations": [],
        "errors": [],
    }


def _completed() -> dict:
    body = _paused()
    body.update({"state": "completed", "status": "validated", "pending_review": None})
    body["routing_history"][0]["next_agent"] = "finish"
    body["agent_contributions"].append(
        {"step": 3, "agent": "requirements_extractor", "action": "tool:search_budgets",
         "tool": "search_budgets", "outcome": "denied", "summary": "not allowed",
         "args_digest": "abc", "duration_ms": 1}
    )
    body["privilege_violations"] = [body["agent_contributions"][-1]]
    return body


# --------------------------------------------------------------------------- #
# URLs, payloads                                                              #
# --------------------------------------------------------------------------- #
def test_the_base_url_is_the_supervisor_route() -> None:
    assert tab.supervisor_url("http://api:8000") == "http://api:8000/v1/estimate/supervisor"
    assert tab.resume_url("http://api:8000", "e1") == (
        "http://api:8000/v1/estimate/supervisor/e1/resume"
    )
    assert tab.state_url("http://api:8000", "e1") == (
        "http://api:8000/v1/estimate/supervisor/e1/state"
    )


def test_the_start_payload_omits_an_empty_id() -> None:
    assert tab.build_start_payload("t") == {"transcript": "t"}
    assert tab.build_start_payload("t", "e1") == {"transcript": "t", "estimation_id": "e1"}


def test_the_resume_payload_is_typed_and_carries_the_overrides() -> None:
    assert tab.build_resume_payload("approve") == {"decision": "approve"}
    payload = tab.build_resume_payload(
        "adjust", overrides={"total_hours": 12}, note="fixed"
    )
    assert payload == {
        "decision": "adjust",
        "estimate_overrides": {"total_hours": 12},
        "note": "fixed",
    }


def test_an_unknown_decision_is_refused() -> None:
    try:
        tab.build_resume_payload("aprrove")
    except ValueError as exc:
        assert "approve" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a typo must not be sent as a decision")


# --------------------------------------------------------------------------- #
# Row builders                                                                #
# --------------------------------------------------------------------------- #
def test_routing_rows_show_source_and_reason() -> None:
    rows = tab.routing_rows(_paused())
    assert rows == [
        {"step": 0, "agent": "requirements_extractor", "source": "llm",
         "reason": "read it"},
    ]


def test_contribution_rows_mark_a_denial() -> None:
    rows = tab.contribution_rows(_completed())
    assert rows[0]["outcome"] == "ok"
    assert rows[1]["outcome"] == "DENIED"


def test_the_summary_reads_the_payload_verbatim() -> None:
    summary = tab.summarise_run(_paused())
    assert summary["state"] == "paused"
    assert summary["status"] == "awaiting_human_review"
    assert summary["total_hours"] == 40
    assert summary["components"] == 1
    assert summary["denials"] == 0


def test_the_review_card_names_reasons_and_threshold() -> None:
    card = tab.pending_card(_paused())
    assert card["reasons"] == ["confidence 0.35 is below the 0.60 threshold"]
    assert card["confidence"] == 0.35 and card["threshold"] == 0.6
    assert tab.pending_card(_completed()) is None


# --------------------------------------------------------------------------- #
# Error mapping                                                               #
# --------------------------------------------------------------------------- #
class _Response:
    def __init__(self, code: int, body: object = None) -> None:
        self.status_code = code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class _HTTPError(Exception):
    def __init__(self, code: int, body: object = None) -> None:
        super().__init__("boom")
        self.response = _Response(code, body)


def test_a_refused_connection_names_the_url() -> None:
    message = tab.describe_error(ConnectionRefusedError(111, "refused"), url="http://x/supervisor")
    assert "http://x/supervisor" in message
    assert "docker compose ps" in message


def test_409_explains_nothing_is_pending() -> None:
    message = tab.describe_error(_HTTPError(409))
    assert "409" in message and "pending" in message.lower()


def test_503_names_the_supervisor_graph() -> None:
    message = tab.describe_error(_HTTPError(503))
    assert "supervisor" in message.lower()


def test_422_surfaces_the_decision_enum() -> None:
    message = tab.describe_error(
        _HTTPError(422, {"detail": [{"loc": ["body", "decision"], "msg": "bad"}]})
    )
    assert "transcript" in message or "100" in message


# --------------------------------------------------------------------------- #
# The render                                                                  #
# --------------------------------------------------------------------------- #
def _fake(pressed: bool):
    import sys
    import types

    fake = types.ModuleType("streamlit")
    fake.session_state = {}
    captured: dict[str, object] = {}

    fake.text_area = lambda label, value=None, height=None, key=None: (
        captured.setdefault("value", value) or ""
    )
    fake.text_input = lambda *a, **k: ""
    fake.button = lambda label=None, *a, **k: pressed
    for name in ("caption", "subheader", "code", "warning", "error", "success", "info"):
        setattr(fake, name, lambda *a, **k: None)
    fake.markdown = lambda text=None, *a, **k: captured.setdefault("md", []).append(text or "")
    fake.table = lambda rows, *a, **k: captured.setdefault("tables", []).append(rows)
    fake.rerun = lambda *a, **k: None
    fake.metric = lambda label, value=None, **k: captured.setdefault("metrics", []).append(
        (label, value)
    )

    class _Col:
        def metric(self, label, value=None, **k):
            captured.setdefault("metrics", []).append((label, value))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class _Spin:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.columns = lambda spec, *a, **k: [_Col() for _ in range(spec if isinstance(spec, int) else len(spec))]
    fake.spinner = lambda *a, **k: _Spin()
    fake.expander = lambda *a, **k: _Spin()
    sys.modules["streamlit"] = fake
    return fake, captured


def test_the_render_seeds_the_transcript_as_a_string(monkeypatch) -> None:
    fake, captured = _fake(pressed=False)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    tab.render_supervisor_tab(base_url="http://test")
    assert isinstance(captured["value"], str)


def test_the_render_shows_the_review_card_when_paused(monkeypatch) -> None:
    fake, captured = _fake(pressed=True)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    tab.render_supervisor_tab(base_url="http://test", poster=lambda p, **k: _paused())
    rendered = "\n".join(captured.get("md") or [])
    assert "below the 0.60 threshold" in rendered


def test_the_module_never_imports_streamlit_at_module_scope() -> None:
    from pathlib import Path

    source = Path(tab.__file__).read_text(encoding="utf-8")
    head = source.split("def render_supervisor_tab", 1)[0]
    assert "import streamlit" not in head


def test_the_loader_mounts_the_supervisor_tab_as_the_seventh() -> None:
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "streamlit_app_loader.py").read_text(
        encoding="utf-8"
    )
    assert "live_graph_tab, supervisor_tab = st.tabs(" in source
    assert '"Supervisor (multi-agent)"' in source
    assert "with supervisor_tab:" in source
    assert "render_supervisor_tab(base_url=API_BASE_URL)" in source
    # The live tab is still mounted (the two flows coexist).
    assert "render_live_graph_tab(base_url=API_BASE_URL)" in source


def test_export_writes_the_five_artifacts(tmp_path) -> None:
    run_dir = tab.export_run_bundle(_paused(), export_root=tmp_path)
    assert sorted(p.name for p in run_dir.iterdir()) == [
        "audit.jsonl",
        "checkpoint.txt",
        "logs.txt",
        "routing.jsonl",
        "run_state.json",
    ]
    assert run_dir.name.endswith("-e1")
    assert "low_confidence_review" in (run_dir / "checkpoint.txt").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# A finished run must land on disk WITHOUT a click                            #
# --------------------------------------------------------------------------- #
def test_a_completed_run_is_exported_automatically(monkeypatch, tmp_path) -> None:
    """The tab held the run only in memory, so `exercises/session-14/` stayed empty."""
    fake, _captured = _fake(pressed=False)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["supervisor_run"] = _completed()

    saved: list[str] = []
    tab.render_supervisor_tab(
        base_url="http://test",
        exporter=lambda body, **k: saved.append(body["estimation_id"]) or tmp_path,
    )
    assert saved == ["e1"]


def test_the_automatic_export_happens_once_per_run(monkeypatch, tmp_path) -> None:
    """A rerun redraws the tab; that must not spray a directory per redraw."""
    fake, _captured = _fake(pressed=False)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["supervisor_run"] = _completed()

    saved: list[str] = []
    exporter = lambda body, **k: saved.append(body["estimation_id"]) or tmp_path  # noqa: E731
    tab.render_supervisor_tab(base_url="http://test", exporter=exporter)
    tab.render_supervisor_tab(base_url="http://test", exporter=exporter)
    assert saved == ["e1"]


def test_a_manual_save_button_always_exports(monkeypatch, tmp_path) -> None:
    fake, _captured = _fake(pressed=False)
    fake.button = lambda label=None, *a, **k: label == "Save run bundle"
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["supervisor_run"] = _completed()
    fake.session_state["supervisor_saved_for"] = "e1"  # auto-save already happened

    saved: list[str] = []
    tab.render_supervisor_tab(
        base_url="http://test",
        exporter=lambda body, **k: saved.append("manual") or tmp_path,
    )
    assert saved == ["manual"]


def test_a_finished_run_says_where_the_bundle_went(monkeypatch, tmp_path) -> None:
    fake, captured = _fake(pressed=False)
    messages: list[str] = []
    fake.success = lambda message, *a, **k: messages.append(message)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["supervisor_run"] = _completed()

    tab.render_supervisor_tab(
        base_url="http://test", exporter=lambda body, **k: tmp_path / "run-e1"
    )
    assert any("run-e1" in m for m in messages), messages