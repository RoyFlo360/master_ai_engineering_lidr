"""The graph tab's pure helpers and bundle export (spec 027).

The tab is a client: these pin that it reads the response fields verbatim and
recomputes nothing (its rendered total equals the payload's), and that it writes
the bundle offline.
"""

from __future__ import annotations

from pathlib import Path

import streamlit_graph_tab as tab


def _body() -> dict:
    return {
        "estimation_id": "s13-ui",
        "checkpointer": "memory",
        "status": "validated",
        "duration_ms": 42,
        "requirements": ["a", "b"],
        "components": [{"name": "Billing", "category": "backend"}],
        "budget_matches": [{"component": "Billing", "amount": 40.0}],
        "estimate": {
            "components": [
                {"name": "Billing", "estimated_hours": 40, "rationale": "median"},
                {"name": "Search", "estimated_hours": None, "rationale": "no refs"},
            ],
            "total_hours": 40,
            "confidence": "high",
        },
        "errors": [],
        "node_events": [
            {"node": "extract_requirements", "message": "2 requirements"},
        ],
        "graph_mermaid": "flowchart TD\n  a --> b\n",
    }


def test_build_payload_omits_an_empty_estimation_id() -> None:
    assert tab.build_graph_payload("t") == {"transcript": "t"}
    assert tab.build_graph_payload("t", "id") == {"transcript": "t", "estimation_id": "id"}


def test_summarise_run_reads_the_payload_verbatim() -> None:
    summary = tab.summarise_run(_body())
    assert summary["status"] == "validated"
    assert summary["total_hours"] == 40
    assert summary["matches"] == 1


def test_component_rows_mark_unbudgeted() -> None:
    rows = tab.component_rows(_body())
    assert rows[0]["hours"] == 40
    assert rows[1]["hours"] == "unbudgeted"


def test_node_rows_and_mermaid() -> None:
    assert tab.node_rows(_body())[0]["node"] == "extract_requirements"
    assert tab.mermaid_of(_body()).startswith("flowchart")


def test_export_bundle_writes_the_files(tmp_path: Path) -> None:
    run_dir = tab.export_bundle(_body(), export_root=tmp_path)
    names = {p.name for p in run_dir.iterdir()}
    assert "run_report.md" in names
    assert "trace.jsonl" in names


# --- the transcript widget seed (regression: it once rendered a list of chars) ---


def test_default_transcript_is_one_string_with_real_newlines() -> None:
    text = tab.default_transcript()
    assert isinstance(text, str)
    assert text.startswith("Reuni"), text[:20]
    assert "\n" in text


def test_default_transcript_carries_no_bom() -> None:
    # The fixture is a copy of the Session-12 kit file, which has a UTF-8 BOM; a
    # leading \ufeff would become the transcript's first character and be sent
    # to the API.
    assert not tab.default_transcript().startswith("\ufeff")


def test_initial_transcript_never_returns_a_list() -> None:
    seeded = tab.initial_transcript()
    assert isinstance(seeded, str)
    assert len(seeded) > 100            # characters of text, not a char list
    assert seeded[0] == "R"


def test_initial_transcript_strips_a_bom_from_a_session_value() -> None:
    assert tab.initial_transcript("\ufeffhello") == "hello"


def test_initial_transcript_prefers_the_session_value() -> None:
    assert tab.initial_transcript("typed by the operator") == "typed by the operator"


def test_the_module_never_char_splits_the_transcript() -> None:
    # The bug this file guards against: `list(some_string)` is a list of chars.
    source = Path(tab.__file__).read_text(encoding="utf-8")
    assert "value=list(" not in source


def test_render_seeds_the_text_area_with_a_string(monkeypatch) -> None:
    """Drive the real render with a fake Streamlit and inspect the widget value."""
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
    fake.button = lambda *a, **k: False        # stop before the request
    fake.caption = lambda *a, **k: None
    fake.subheader = lambda *a, **k: None
    fake.table = lambda *a, **k: None
    fake.markdown = lambda *a, **k: None
    fake.code = lambda *a, **k: None
    fake.warning = lambda *a, **k: None
    fake.error = lambda *a, **k: None
    monkeypatch.setitem(sys.modules, "streamlit", fake)

    tab.render_graph_tab(base_url="http://test", export=False)

    value = captured["value"]
    assert isinstance(value, str), f"widget got {type(value).__name__}, not str"
    assert "\n" in value
    assert not value.startswith("\ufeff")


# --- error messages (never a raw repr in the UI) ----------------------------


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


def test_a_refused_connection_names_the_url_and_the_next_step() -> None:
    # The exact symptom reported: [Errno 111] Connection refused.
    message = tab.describe_graph_error(
        ConnectionRefusedError(111, "Connection refused"), url="http://api:8000/v1/estimate/graph"
    )
    assert "Cannot reach the estimator API" in message
    assert "http://api:8000/v1/estimate/graph" in message
    assert "docker compose ps" in message
    assert "Errno" not in message  # no raw repr


def test_503_explains_the_graph_not_the_api_key() -> None:
    # The graph route's 503 is 'could not build the graph', not 'no OpenAI key'.
    message = tab.describe_graph_error(_HTTPError(503, {"detail": "Estimation graph is not available."}))
    assert "could not build the estimation graph" in message
    assert "graph_init_failed" in message
    assert "OpenAI" not in message


def test_422_surfaces_the_field_and_the_bound() -> None:
    body = {
        "detail": [
            {
                "loc": ["body", "transcript"],
                "msg": "String should have at least 100 characters",
            }
        ]
    }
    message = tab.describe_graph_error(_HTTPError(422, body))
    assert "transcript" in message
    assert "at least 100 characters" in message


def test_502_and_500_point_at_the_api_logs() -> None:
    for status in (502, 500):
        message = tab.describe_graph_error(_HTTPError(status, {"detail": "nope"}))
        assert "docker compose logs api" in message
        assert "nope" not in message  # the generic body is not quoted at the user


def test_an_unexpected_status_still_reports_the_code() -> None:
    message = tab.describe_graph_error(_HTTPError(418, {"detail": "teapot"}))
    assert "HTTP 418" in message
    assert "teapot" in message


def test_the_render_shows_the_friendly_message_not_the_exception() -> None:
    import sys
    import types

    shown: list[str] = []
    fake = types.ModuleType("streamlit")
    fake.session_state = {}
    fake.text_area = lambda *a, **k: "x" * 120
    fake.text_input = lambda *a, **k: ""
    fake.button = lambda *a, **k: True
    fake.error = lambda msg, *a, **k: shown.append(msg)
    fake.caption = lambda *a, **k: None
    sys.modules["streamlit"] = fake

    def _refused(payload, *, base_url=None, client=None):
        raise ConnectionRefusedError(111, "Connection refused")

    tab.render_graph_tab(base_url="http://api:8000", poster=_refused, export=False)
    assert shown, "the tab reported nothing"
    assert "Cannot reach the estimator API" in shown[0]
    assert "docker compose ps" in shown[0]
    # The raw repr is replaced, not echoed — that was the bug.
    assert "Errno 111" not in shown[0]
    assert "Traceback" not in shown[0]
