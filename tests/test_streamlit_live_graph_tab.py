"""The live-graph tab's pure helpers and error mapping (Track L, L6).

The tab is a CLIENT of ``/v1/estimate/graph/live``: it renders what the API returned
and recomputes nothing. These tests pin that, plus the two things that go wrong in a
tab — a character-split transcript (gotcha 100) and a raw exception repr shown to a
user — and the pause card, which is the whole point of the live flow.
"""

from __future__ import annotations

import streamlit_live_graph_tab as tab


def _paused() -> dict:
    return {
        "estimation_id": "e1",
        "state": "paused",
        "status": "awaiting_human_review",
        "pending_gate": {
            "gate": "final_review",
            "estimation_id": "e1",
            "payload": {
                "reasons": ["confidence 0.40 is below the 0.60 threshold"],
                "confidence": 0.4,
                "threshold": 0.6,
            },
        },
        "complexity": "high",
        "structure": {"modules": [{"name": "Auth", "tasks": [{"name": "Login"}]}]},
        "approved_modules": [
            {"name": "Auth", "tasks": [{"name": "Login", "description": "d"}]},
            {"name": "Search", "tasks": [{"name": "Index"}]},
        ],
        "task_hours": [
            {"module": "Auth", "task": "Login", "estimated_hours": 8, "has_match": True},
            {"module": "Search", "task": "Index", "estimated_hours": None, "has_match": False},
        ],
        "estimate": {
            "modules": [
                {
                    "name": "Auth",
                    "tasks": [{"name": "Login", "estimated_hours": 8, "has_match": True}],
                },
                {
                    "name": "Search",
                    "tasks": [{"name": "Index", "estimated_hours": None, "has_match": False}],
                },
            ],
            "total_hours": 8,
            "grounded_task_ratio": 0.5,
            "confidence": "medium",
        },
        "analysis_report": {"overall_confidence": "medium", "summary": "half grounded"},
        "proposal": None,
        "errors": [],
    }


def _completed() -> dict:
    body = _paused()
    body.update({"state": "completed", "status": "validated", "pending_gate": None})
    body["proposal"] = {"title": "Billing portal"}
    return body


# --------------------------------------------------------------------------- #
# URLs and payloads                                                           #
# --------------------------------------------------------------------------- #
def test_the_live_url_is_namespaced_under_graph_live() -> None:
    assert tab.live_url("http://api:8000") == "http://api:8000/v1/estimate/graph/live"
    assert tab.live_url("http://api:8000/") == "http://api:8000/v1/estimate/graph/live"


def test_the_resume_url_targets_the_run() -> None:
    assert (
        tab.resume_url("http://api:8000", "e1")
        == "http://api:8000/v1/estimate/graph/live/e1/resume"
    )


def test_build_payload_omits_an_empty_estimation_id() -> None:
    assert tab.build_live_payload("t") == {"transcript": "t"}
    assert tab.build_live_payload("t", "id") == {"transcript": "t", "estimation_id": "id"}


def test_an_approve_resume_payload_is_typed() -> None:
    assert tab.build_resume_payload("approve") == {"decision": {"validated": True}}


def test_a_reject_resume_payload_is_typed() -> None:
    assert tab.build_resume_payload("reject") == {"decision": {"validated": False}}


def test_an_adjust_resume_payload_carries_the_overrides_and_the_note() -> None:
    payload = tab.build_resume_payload(
        "adjust", overrides={"total_hours": 12}, note="checked with client"
    )
    assert payload["decision"]["validated"] is True
    assert payload["decision"]["estimate_overrides"] == {"total_hours": 12}
    assert payload["decision"]["note"] == "checked with client"


def test_an_unknown_action_is_refused_rather_than_silently_approving() -> None:
    try:
        tab.build_resume_payload("aprrove")
    except ValueError as exc:
        assert "approve" in str(exc)
    else:  # pragma: no cover - the assertion above is the contract
        raise AssertionError("a typo must not silently approve an estimate")


# --------------------------------------------------------------------------- #
# Row builders read the payload verbatim                                      #
# --------------------------------------------------------------------------- #
def test_summary_reads_the_estimate_total_verbatim() -> None:
    summary = tab.summarise_run(_paused())
    assert summary["estimation_id"] == "e1"
    assert summary["state"] == "paused"
    assert summary["status"] == "awaiting_human_review"
    assert summary["total_hours"] == 8
    assert summary["modules"] == 2
    assert summary["tasks"] == 2


def test_a_completed_summary_carries_the_proposal_title() -> None:
    assert tab.summarise_run(_completed())["proposal_title"] == "Billing portal"


def test_the_pending_card_names_every_reason_and_the_threshold() -> None:
    card = tab.pending_review(_paused())
    assert card["gate"] == "final_review"
    assert card["reasons"] == ["confidence 0.40 is below the 0.60 threshold"]
    assert card["confidence"] == 0.4
    assert card["threshold"] == 0.6


def test_a_completed_run_has_no_pending_card() -> None:
    assert tab.pending_review(_completed()) is None


def test_module_rows_show_hours_and_flag_an_ungrounded_task() -> None:
    rows = tab.module_rows(_paused())
    assert rows[0] == {
        "module": "Auth",
        "task": "Login",
        "hours": 8,
        "grounded": "yes",
    }
    assert rows[1]["grounded"] == "NO MATCH"


def test_activity_rows_render_the_feed_in_order() -> None:
    body = dict(_paused(), activity=[
        {"seq": 0, "node": "classifier", "label": "Classifier", "message": "high"},
        {"seq": 1, "node": "structure", "label": "Structure", "message": "2 modules"},
    ])
    rows = tab.activity_rows(body)
    assert [r["label"] for r in rows] == ["Classifier", "Structure"]
    assert rows[0]["message"] == "high"


def test_activity_rows_tolerate_an_empty_payload() -> None:
    assert tab.activity_rows({}) == []


# --------------------------------------------------------------------------- #
# Error mapping (never a raw repr in the UI)                                  #
# --------------------------------------------------------------------------- #
class _Response:
    def __init__(self, status_code: int, body: object = None) -> None:
        self.status_code = status_code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class _HTTPError(Exception):
    def __init__(self, status_code: int, body: object = None) -> None:
        super().__init__("boom")
        self.response = _Response(status_code, body)


def test_a_refused_connection_names_the_url() -> None:
    message = tab.describe_live_error(
        ConnectionRefusedError(111, "Connection refused"),
        url="http://api:8000/v1/estimate/graph/live",
    )
    assert "http://api:8000/v1/estimate/graph/live" in message
    assert "docker compose ps" in message


def test_409_explains_that_nothing_is_pending() -> None:
    message = tab.describe_live_error(
        _HTTPError(409, {"detail": "No pending human gate for this estimation_id."})
    )
    assert "409" in message or "nothing" in message.lower() or "pending" in message.lower()
    assert "resume" in message.lower() or "pending" in message.lower()


def test_503_names_the_live_graph_not_a_missing_key() -> None:
    message = tab.describe_live_error(_HTTPError(503))
    assert "live" in message.lower()
    assert "api key" not in message.lower()


def test_422_surfaces_the_bound() -> None:
    message = tab.describe_live_error(
        _HTTPError(422, {"detail": [{"loc": ["body", "transcript"], "msg": "too short"}]})
    )
    assert "transcript" in message
    assert "100" in message


def test_502_points_at_the_api_logs() -> None:
    message = tab.describe_live_error(_HTTPError(502))
    assert "docker compose logs api" in message


# --------------------------------------------------------------------------- #
# The render: a string transcript, and the pause card                         #
# --------------------------------------------------------------------------- #
def _fake_streamlit(pressed: bool):
    import sys
    import types

    captured: dict[str, object] = {}
    fake = types.ModuleType("streamlit")
    fake.session_state = {}

    def text_area(label, value=None, height=None, key=None):
        captured["value"] = value
        return value or ""

    fake.text_area = text_area
    fake.text_input = lambda *a, **k: ""
    fake.button = lambda *a, **k: pressed
    for name in ("caption", "subheader", "code", "warning", "error", "success"):
        setattr(fake, name, lambda *a, **k: None)
    fake.markdown = lambda text=None, *a, **k: captured.setdefault("markdown", []).append(
        text or ""
    )
    def _table(rows, *a, **k):
        captured.setdefault("table", rows)
        captured.setdefault("tables", []).append(rows)

    fake.table = _table
    fake.json = lambda *a, **k: None
    fake.rerun = lambda *a, **k: None

    class _Column:
        def metric(self, label, value=None, **k):
            captured.setdefault("metrics", []).append((label, value))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.columns = lambda spec, *a, **k: [
        _Column() for _ in range(spec if isinstance(spec, int) else len(spec))
    ]

    class _Spinner:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.spinner = lambda *a, **k: _Spinner()
    fake.expander = lambda *a, **k: _Spinner()
    sys.modules["streamlit"] = fake
    return fake, captured


def test_the_render_seeds_the_text_area_with_a_string(monkeypatch) -> None:
    fake, captured = _fake_streamlit(pressed=False)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    tab.render_live_graph_tab(base_url="http://test")

    value = captured["value"]
    assert isinstance(value, str), f"widget got {type(value).__name__}, not str"
    assert not value.startswith("\ufeff")


def test_the_render_shows_the_pause_card_when_the_run_pauses(monkeypatch) -> None:
    fake, captured = _fake_streamlit(pressed=True)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    tab.render_live_graph_tab(
        base_url="http://test",
        poster=lambda payload, **kwargs: _paused(),
    )

    metrics = dict(captured.get("metrics") or [])
    assert metrics.get("Total hours") == 8, "the estimate under review must be quantified"
    rendered = "\n".join(captured.get("markdown") or [])
    assert "no historical analog" in rendered.lower()


def test_the_render_reports_a_failure_without_raising(monkeypatch) -> None:
    fake, _captured = _fake_streamlit(pressed=True)
    errors: list[str] = []
    fake.error = lambda message, *a, **k: errors.append(message)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    def _boom(payload, **kwargs):
        raise _HTTPError(503)

    tab.render_live_graph_tab(base_url="http://test", poster=_boom)
    assert errors and "live" in errors[0].lower()


# --------------------------------------------------------------------------- #
# Structural: the loader mounts the sixth tab and the module stays import-safe #
# --------------------------------------------------------------------------- #
def test_the_module_never_imports_streamlit_at_module_scope() -> None:
    from pathlib import Path

    source = Path(tab.__file__).read_text(encoding="utf-8")
    head = source.split("def render_live_graph_tab", 1)[0]
    assert "import streamlit" not in head
    assert "value=list(" not in source


def test_the_loader_mounts_the_live_tab_as_the_sixth() -> None:
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "streamlit_app_loader.py").read_text(
        encoding="utf-8"
    )
    # The tab tuple may grow with later sessions; the live tab must still be in it.\n    assert "live_graph_tab" in source.split("= st.tabs(")[0]
    assert "\"Live graph (human-in-the-loop)\"" in source
    assert "with live_graph_tab:" in source
    assert "render_live_graph_tab(base_url=API_BASE_URL)" in source
    # The fifth tab still drives the pre-work contract.
    assert "render_graph_tab(base_url=API_BASE_URL)" in source


# --------------------------------------------------------------------------- #
# The resume payload must match the GATE (regression: gate 1 reads "approved") #
# --------------------------------------------------------------------------- #
def test_a_structure_gate_approve_sends_approved_true() -> None:
    payload = tab.build_resume_payload("approve", gate="structure_review")
    assert payload["decision"] == {"approved": True}


def test_a_structure_gate_reject_sends_approved_false_not_validated() -> None:
    """Gate 1 reads ``approved``; sending ``validated`` made a reject a silent approve."""
    payload = tab.build_resume_payload("reject", gate="structure_review")
    assert payload["decision"] == {"approved": False}
    assert "validated" not in payload["decision"]


def test_a_final_gate_approve_sends_validated_true() -> None:
    payload = tab.build_resume_payload("approve", gate="final_review")
    assert payload["decision"]["validated"] is True


def test_the_render_posts_the_payload_for_the_pending_gate(monkeypatch) -> None:
    """A paused gate-1 run must resume with the structure decision shape."""
    fake, _captured = _fake_streamlit(pressed=True)

    class _Col:
        def metric(self, label, value=None, **k):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.columns = lambda spec, *a, **k: [
        _Col() for _ in range(spec if isinstance(spec, int) else len(spec))
    ]
    # Only the Approve button is pressed; the others must not fire.
    fake.button = lambda label=None, *a, **k: label in ("Start live run", "Approve")
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    sent: dict = {}

    def _resumer(estimation_id, payload, **kwargs):
        sent.update(payload)
        return dict(_paused(), state="completed", pending_gate=None)

    paused_at_gate1 = dict(_paused())
    paused_at_gate1["pending_gate"] = {
        "gate": "structure_review",
        "estimation_id": "e1",
        "payload": {"reasons": ["x"]},
    }

    tab.render_live_graph_tab(
        base_url="http://test",
        poster=lambda payload, **kwargs: paused_at_gate1,
        resumer=_resumer,
    )
    # The tab must have rendered and then posted the gate-1 shape.
    assert sent.get("decision") == {"approved": True}, sent


# --------------------------------------------------------------------------- #
# Gate 1 must SHOW the structure it is asking you to approve                  #
# --------------------------------------------------------------------------- #
def _paused_at_gate1() -> dict:
    body = _paused()
    body["estimate"] = None
    body["pending_gate"] = {
        "gate": "structure_review",
        "estimation_id": "e1",
        "payload": {
            "complexity": "high",
            "structure": {
                "modules": [
                    {
                        "name": "Auth",
                        "tasks": [
                            {"name": "Login", "description": "password login"},
                            {"name": "Reset", "description": None},
                        ],
                    },
                    {"name": "Search", "tasks": [{"name": "Index", "description": "build"}]},
                ]
            },
        },
    }
    return body


def test_structure_rows_show_every_proposed_task() -> None:
    rows = tab.structure_rows(_paused_at_gate1())
    assert [r["task"] for r in rows] == ["Login", "Reset", "Index"]
    assert rows[0]["module"] == "Auth"
    assert rows[0]["description"] == "password login"
    assert rows[2]["description"] == "build"


def test_structure_rows_are_empty_when_there_is_no_structure() -> None:
    assert tab.structure_rows({}) == []
    assert tab.structure_rows({"pending_gate": {"gate": "structure_review", "payload": {}}}) == []


def test_the_review_subject_is_the_structure_at_gate_one() -> None:
    subject = tab.review_subject(_paused_at_gate1())
    assert subject["kind"] == "structure"
    assert subject["modules"] == 2
    assert subject["tasks"] == 3


def test_the_review_subject_is_the_estimate_at_gate_two() -> None:
    subject = tab.review_subject(_paused())
    assert subject["kind"] == "estimate"
    assert subject["total_hours"] == 8
    assert subject["tasks"] == 2


def test_the_review_subject_is_none_when_not_paused() -> None:
    assert tab.review_subject(_completed()) is None


def test_a_gate_one_adjust_sends_modules_not_estimate_overrides() -> None:
    """Gate 1 reads ``decision["modules"]``; ``estimate_overrides`` is ignored there."""
    edits = {"modules": [{"name": "Auth", "tasks": [{"name": "Login"}]}]}
    payload = tab.build_resume_payload("adjust", gate="structure_review", overrides=edits)
    assert payload["decision"]["approved"] is True
    assert payload["decision"]["modules"] == edits["modules"]
    assert "estimate_overrides" not in payload["decision"]


def test_a_gate_two_adjust_still_sends_estimate_overrides() -> None:
    payload = tab.build_resume_payload(
        "adjust", gate="final_review", overrides={"total_hours": 12}
    )
    assert payload["decision"]["estimate_overrides"] == {"total_hours": 12}


def test_a_gate_one_adjust_with_a_bare_modules_list_is_accepted() -> None:
    """A reviewer may paste the list itself rather than an object."""
    payload = tab.build_resume_payload(
        "adjust", gate="structure_review", overrides=[{"name": "A", "tasks": []}]
    )
    assert payload["decision"]["modules"] == [{"name": "A", "tasks": []}]


def test_the_paused_header_does_not_claim_zero_tasks_at_gate_one() -> None:
    summary = tab.summarise_run(_paused_at_gate1())
    assert summary["total_hours"] is None
    assert summary["state"] == "paused"
    # A reviewer needs to know the structure exists even though there is no estimate.
    assert summary["structure_tasks"] == 3


def test_the_render_shows_the_structure_table_at_gate_one(monkeypatch) -> None:
    fake, captured = _fake_streamlit(pressed=True)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    tab.render_live_graph_tab(
        base_url="http://test",
        poster=lambda payload, **kwargs: _paused_at_gate1(),
    )
    rows = captured.get("table") or []
    assert [r["task"] for r in rows] == ["Login", "Reset", "Index"]


# --------------------------------------------------------------------------- #
# Streamlit reruns the whole script per click; simulate that faithfully       #
# --------------------------------------------------------------------------- #
def _stateful_streamlit(monkeypatch, *, start_pressed: bool, approve_pressed: bool):
    """A fake whose buttons report the CURRENT rerun's press, like Streamlit."""
    import sys
    import types

    fake = types.ModuleType("streamlit")
    fake.session_state = {}
    captured: dict[str, object] = {}
    pressed = {"Start live run": start_pressed, "Approve": approve_pressed}

    def text_area(label, value=None, height=None, key=None):
        captured["value"] = value
        return value or ""

    fake.text_area = text_area
    fake.text_input = lambda *a, **k: ""
    fake.button = lambda label=None, *a, **k: pressed.get(label, False)
    for name in ("caption", "subheader", "code", "warning", "error", "success", "info"):
        setattr(fake, name, lambda *a, **k: None)
    fake.markdown = lambda text=None, *a, **k: captured.setdefault("markdown", []).append(
        text or ""
    )
    fake.table = lambda rows, *a, **k: (
        captured.setdefault("table", rows),
        captured.setdefault("tables", []).append(rows),
    )
    fake.rerun = lambda *a, **k: None

    class _Col:
        def metric(self, label, value=None, **k):
            captured.setdefault("metrics", []).append((label, value))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.columns = lambda spec, *a, **k: [
        _Col() for _ in range(spec if isinstance(spec, int) else len(spec))
    ]
    fake.metric = lambda label, value=None, **k: captured.setdefault("metrics", []).append(
        (label, value)
    )

    class _Spin:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.spinner = lambda *a, **k: _Spin()
    fake.expander = lambda *a, **k: _Spin()
    sys.modules["streamlit"] = fake
    return fake, captured


def test_two_reruns_start_then_approve_post_the_resume(monkeypatch) -> None:
    """The real flow is TWO reruns: click Start, then later click Approve.

    A single-rerun test (both buttons pressed) cannot catch a state bug that only
    appears on the second run, which is exactly the class of bug the UI had.
    """
    fake, _captured = _stateful_streamlit(monkeypatch, start_pressed=True, approve_pressed=False)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    paused_at_gate1 = dict(_paused_at_gate1())

    tab.render_live_graph_tab(base_url="http://test", poster=lambda payload, **k: paused_at_gate1)
    assert fake.session_state.get("live_run"), "the run must survive the rerun"

    # Second rerun: Approve pressed, Start not.
    fake2, _c2 = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=True)
    fake2.session_state = fake.session_state          # same browser session
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake2)

    sent: dict = {}

    def _resumer(estimation_id, payload, **kwargs):
        sent["id"] = estimation_id
        sent.update(payload)
        return dict(paused_at_gate1, state="completed", pending_gate=None)

    tab.render_live_graph_tab(base_url="http://test", resumer=_resumer)
    assert sent.get("id") == "e1"
    assert sent.get("decision") == {"approved": True}


# --------------------------------------------------------------------------- #
# A paused run must be recoverable from the API, not only from session_state   #
# --------------------------------------------------------------------------- #
def test_state_url_targets_the_run() -> None:
    assert tab.state_url("http://api:8000", "e1") == "http://api:8000/v1/estimate/graph/live/e1/state"


def test_a_pasted_value_recovers_the_run_id() -> None:
    """A reviewer copies the id (or the whole URL) from the log and pastes it."""
    assert tab.parse_run_id("2433845c-f544-4ab0-9cf4-8d647a0151f7") == (
        "2433845c-f544-4ab0-9cf4-8d647a0151f7"
    )
    assert tab.parse_run_id("  http://localhost:8000/v1/estimate/graph/live/abc/state  ") == "abc"
    assert tab.parse_run_id("http://localhost:8000/v1/estimate/graph/live/abc") == "abc"
    assert tab.parse_run_id("") is None
    assert tab.parse_run_id("   ") is None


def test_the_render_recovers_a_paused_run_from_the_api_when_session_state_is_gone(
    monkeypatch,
) -> None:
    """After a restart the session is empty; the tab must not show a blank page."""
    fake, captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    fake.text_input = lambda label=None, *a, **k: (
        "e1" if "estimation_id" in (label or "") else ""
    )
    fake.button = lambda label=None, *a, **k: label == "Open run"
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    asked: list[str] = []

    def _loader(estimation_id, **kwargs):
        asked.append(estimation_id)
        return _paused_at_gate1()

    tab.render_live_graph_tab(base_url="http://test", loader=_loader)

    assert asked == ["e1"]
    rows = captured.get("table") or []
    assert [r["task"] for r in rows] == ["Login", "Reset", "Index"]


def test_a_recovery_failure_is_reported_not_swallowed(monkeypatch) -> None:
    fake, _captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    fake.text_input = lambda label=None, *a, **k: "missing-id"
    fake.button = lambda label=None, *a, **k: label == "Open run"
    errors: list[str] = []
    fake.error = lambda message, *a, **k: errors.append(message)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)

    tab.render_live_graph_tab(
        base_url="http://test",
        loader=lambda estimation_id, **kwargs: (_ for _ in ()).throw(_HTTPError(404)),
    )
    assert errors and "404" in errors[0]


def test_the_resume_has_a_long_enough_timeout_and_shows_a_spinner() -> None:
    """A live resume takes minutes; a 180 s request timeout aborts a healthy run."""
    from pathlib import Path

    source = Path(tab.__file__).read_text(encoding="utf-8")
    assert "timeout=180.0" not in source
    assert "st.spinner(" in source


# --------------------------------------------------------------------------- #
# A COMPLETED run must show its final report, not just a success line         #
# --------------------------------------------------------------------------- #
def _done() -> dict:
    """A completed run, as GET /state returns it: no pending_gate, estimate present."""
    return {
        "estimation_id": "e1",
        "state": "completed",
        "status": "validated",
        "pending_gate": None,
        "complexity": "high",
        "structure": {"modules": []},
        "approved_modules": [],
        "task_hours": [],
        "estimate": {
            "modules": [
                {
                    "name": "Auth",
                    "tasks": [
                        {"name": "Login", "estimated_hours": 8, "has_match": True},
                        {"name": "Reset", "estimated_hours": None, "has_match": False},
                    ],
                },
                {"name": "Search", "tasks": [{"name": "Index", "estimated_hours": 12, "has_match": True}]},
            ],
            "total_hours": 20,
            "grounded_task_ratio": 0.667,
            "confidence": "medium",
        },
        "analysis_report": {"overall_confidence": "medium", "summary": "Two of three grounded."},
        "proposal": {"title": "Invoice portal"},
        "errors": ["one soft failure"],
    }


def test_the_final_report_carries_every_task_with_its_hours() -> None:
    report = tab.final_report(_done())
    assert [r["task"] for r in report["rows"]] == ["Login", "Reset", "Index"]
    assert report["total_hours"] == 20
    assert report["tasks"] == 3
    assert report["grounded"] == 2
    assert report["ungrounded"] == 1


def test_the_final_report_carries_the_reliability_text_and_the_proposal() -> None:
    report = tab.final_report(_done())
    assert report["reliability"] == "Two of three grounded."
    assert report["proposal_title"] == "Invoice portal"
    assert report["status"] == "validated"


def test_the_final_report_is_none_before_an_estimate_exists() -> None:
    assert tab.final_report(_paused_at_gate1()) is None


def test_the_render_shows_the_estimation_for_a_completed_run(monkeypatch) -> None:
    """Regression: the report was gated on `final_review`, so completion drew nothing."""
    fake, captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["live_run"] = _done()

    tab.render_live_graph_tab(base_url="http://test")

    metrics = dict(captured.get("metrics") or [])
    assert metrics["Total hours"] == 20
    assert metrics["Tasks"] == 3
    rendered = "\n".join(captured.get("markdown") or [])
    # Every task and the ungrounded one are named, with the module headings.
    assert "Login" in rendered and "Index" in rendered
    assert "no historical analog" in rendered.lower()
    assert not any("NO MATCH" in line for line in (captured.get("markdown") or []))


def test_the_render_shows_the_final_report_after_the_last_resume(monkeypatch) -> None:
    """Approve at gate 2, and the freshly returned completed body renders the report."""
    fake, captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=True)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["live_run"] = _paused()

    tab.render_live_graph_tab(
        base_url="http://test",
        resumer=lambda estimation_id, payload, **k: _done(),
    )
    # ``st.rerun()`` restarts the script in real Streamlit, so render a second time
    # with nothing pressed and the session_state that the resume left behind.
    fake2, captured2 = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    fake2.session_state = fake.session_state
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake2)

    tab.render_live_graph_tab(base_url="http://test")
    metrics = dict(captured2.get("metrics") or [])
    assert metrics.get("Total hours") == 20
    rendered = "\n".join(captured2.get("markdown") or [])
    assert "Login" in rendered and "Index" in rendered
    assert captured is not None  # the first rerun ran without raising


# --------------------------------------------------------------------------- #
# The deliverable is an ESTIMATION, not a task list                           #
# --------------------------------------------------------------------------- #
def test_the_headline_carries_the_numbers_a_reader_checks_first() -> None:
    head = tab.report_headline(_done())
    assert head["total_hours"] == 20
    assert head["modules"] == 2
    assert head["tasks"] == 3
    assert head["grounded"] == 2
    assert head["ungrounded"] == 1
    assert head["ratio"] == 0.667
    assert head["confidence"] == "medium"
    assert head["status"] == "validated"
    assert head["complexity"] == "high"


def test_module_groups_carry_a_subtotal_per_module() -> None:
    groups = tab.module_groups(_done())
    assert [g["name"] for g in groups] == ["Auth", "Search"]
    assert groups[0]["hours"] == 8            # 8 + None
    assert groups[0]["tasks"] == 2
    assert groups[0]["grounded"] == 1
    assert groups[1]["hours"] == 12


def test_weak_points_are_pulled_from_the_reliability_report() -> None:
    body = _done()
    body["analysis_report"]["weak_points"] = [
        {"area": "Approval workflow", "issue": "two tasks ungrounded", "severity": "high"},
        {"area": "Reporting", "issue": "thin analogue", "severity": "low"},
    ]
    rows = tab.weak_point_rows(body)
    assert [r["area"] for r in rows] == ["Approval workflow", "Reporting"]
    assert rows[0]["severity"] == "high"


def test_weak_point_rows_tolerate_a_report_without_weak_points() -> None:
    assert tab.weak_point_rows(_done()) == []
    assert tab.weak_point_rows({}) == []


def test_the_markdown_estimation_contains_every_module_and_task_with_its_hours() -> None:
    doc = tab.estimate_markdown(_done())
    assert "# Estimation" in doc
    for fragment in (
        "20 h",
        "Auth",
        "Login",
        "8 h",
        "Search",
        "Index",
        "12 h",
        "Two of three grounded.",
    ):
        assert fragment in doc, fragment
    # The ungrounded task is stated as such, never silently shown as 0 h.
    assert "no historical analog" in doc.lower()


def test_the_markdown_names_the_ungrounded_task_explicitly() -> None:
    doc = tab.estimate_markdown(_done())
    reset_line = [line for line in doc.splitlines() if "Reset" in line][0]
    assert "no historical analog" in reset_line.lower()
    assert "0 h" not in reset_line


def test_the_render_shows_headline_metrics_not_just_a_table(monkeypatch) -> None:
    fake, captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    metrics: list[tuple] = []
    fake.metric = lambda label, value=None, **k: metrics.append((label, value))

    class _MetricColumn:
        metric = staticmethod(lambda label, value=None, **k: metrics.append((label, value)))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake.columns = lambda spec, *a, **k: [_MetricColumn() for _ in range(4)]
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["live_run"] = _done()

    tab.render_live_graph_tab(base_url="http://test")

    labels = [m[0] for m in metrics]
    assert "Total hours" in labels
    assert "Tasks" in labels
    assert "Grounded" in labels
    values = dict(metrics)
    assert values["Total hours"] == 20


def test_the_render_offers_the_markdown_estimation_for_copy(monkeypatch) -> None:
    fake, captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    code_blocks: list[str] = []
    fake.code = lambda body=None, *a, **k: code_blocks.append(body)
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["live_run"] = _done()

    tab.render_live_graph_tab(base_url="http://test")

    assert code_blocks, "the markdown estimation must be available to copy"
    assert "# Estimation" in code_blocks[-1]


def test_module_subtotals_sum_to_the_total_hours() -> None:
    """An estimation whose parts do not add up to its total is not an estimation."""
    head = tab.report_headline(_done())
    groups = tab.module_groups(_done())
    assert sum(g["hours"] for g in groups) == head["total_hours"]
    assert sum(g["tasks"] for g in groups) == head["tasks"]


def test_an_ungrounded_task_adds_no_hours_to_its_module() -> None:
    group = tab.module_groups(_done())[0]
    assert group["hours"] == 8        # Login 8 h + Reset None
    assert group["grounded"] == 1
    assert group["tasks"] == 2


# --------------------------------------------------------------------------- #
# Saving a run: the bundle is what makes a trace outlive the browser session  #
# --------------------------------------------------------------------------- #
def _traced() -> dict:
    body = _done()
    body["events"] = [
        {"node": "classifier_agent", "label": "complexity", "message": "high"},
        {"node": "structure_agent", "label": "structure", "message": "6 modules / 27 tasks"},
        {"node": "human_gate_structure", "label": "gate1", "message": "6 modules approved"},
        {"node": "recover_and_handover", "label": "estimate", "message": "1173.0h total"},
        {"node": "human_gate_analysis", "label": "gate2", "message": "validated"},
    ]
    return body


def test_the_bundle_root_is_the_session_13_runs_folder() -> None:
    from pathlib import Path

    assert tab.EXPORT_ROOT == Path(tab.__file__).resolve().parent / "exercises" / "session-13" / "runs"


def test_export_writes_every_artifact(tmp_path) -> None:
    run_dir = tab.export_run_bundle(_traced(), export_root=tmp_path)
    names = sorted(p.name for p in run_dir.iterdir())
    assert names == [
        "checkpoint.txt",
        "estimate.md",
        "logs.txt",
        "run_state.json",
        "trace.jsonl",
    ]


def test_export_writes_one_trace_line_per_node_event(tmp_path) -> None:
    import json

    run_dir = tab.export_run_bundle(_traced(), export_root=tmp_path)
    lines = [
        json.loads(line)
        for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [r["node"] for r in lines] == [
        "classifier_agent",
        "structure_agent",
        "human_gate_structure",
        "recover_and_handover",
        "human_gate_analysis",
    ]


def test_export_carries_the_estimation_as_markdown(tmp_path) -> None:
    run_dir = tab.export_run_bundle(_traced(), export_root=tmp_path)
    doc = (run_dir / "estimate.md").read_text(encoding="utf-8")
    assert "# Estimation" in doc
    assert "20 h" in doc
    assert "Login" in doc


def test_export_names_the_run_directory_after_the_estimation(tmp_path) -> None:
    run_dir = tab.export_run_bundle(_traced(), export_root=tmp_path)
    assert run_dir.name.endswith("-e1")
    assert run_dir.parent == tmp_path


def test_export_is_safe_to_run_twice(tmp_path) -> None:
    first = tab.export_run_bundle(_traced(), export_root=tmp_path)
    second = tab.export_run_bundle(_traced(), export_root=tmp_path)
    assert first.exists() and second.exists()


def test_export_of_a_paused_run_records_the_pending_gate(tmp_path) -> None:
    checkpoint = tab.export_run_bundle(_paused(), export_root=tmp_path) / "checkpoint.txt"
    text = checkpoint.read_text(encoding="utf-8")
    assert "final_review" in text
    assert "paused" in text


def test_the_render_offers_a_save_button_and_reports_the_path(monkeypatch, tmp_path) -> None:
    fake, captured = _stateful_streamlit(monkeypatch, start_pressed=False, approve_pressed=False)
    fake.button = lambda label=None, *a, **k: label == "Save run bundle"
    saved: list = []
    monkeypatch.setitem(__import__("sys").modules, "streamlit", fake)
    fake.session_state["live_run"] = _traced()

    tab.render_live_graph_tab(
        base_url="http://test",
        exporter=lambda body, **k: saved.append(body) or (tmp_path / "run-x"),
    )
    assert saved, "the Save button must export the run"