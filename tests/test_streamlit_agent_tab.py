"""Tests for the Streamlit agent tab (Session 12).

The pure helpers first, then ``render_agent_tab`` against a fake poster. The rule
that matters most: the tab recomputes nothing — a rendered cost is the payload's
cost.
"""

from __future__ import annotations

import streamlit_agent_tab as tab


def _result() -> dict:
    return {
        "estimate": {
            "components": [
                {"name": "Auth", "estimated_hours": 230.0, "rationale": "median"}
            ],
            "total_hours": 230.0,
            "assumptions": ["Rails"],
            "confidence": "medium",
        },
        "trace": {
            "steps": [
                {
                    "step": 1,
                    "reasoning_summary": "decompose",
                    "tool": "search_budgets",
                    "tool_args": {"query": "auth"},
                    "observation": "1 item",
                }
            ]
        },
        "iterations": 2,
        "stopped_reason": "completed",
        "usage": {"tokens_in": 1000, "tokens_out": 500, "cost_usd": 0.00125},
    }


# --- pure helpers ----------------------------------------------------------


def test_build_request_payload_matches_the_endpoint_contract() -> None:
    payload = tab.build_request_payload("a transcript", max_iterations=7, top_k=3)

    assert payload == {"transcript": "a transcript", "max_iterations": 7, "top_k": 3}


def test_summarise_run_reads_the_payload_verbatim() -> None:
    summary = tab.summarise_run(_result())

    assert summary["iterations"] == 2
    assert summary["cost_usd"] == 0.00125


def test_trace_rows_has_one_row_per_step() -> None:
    rows = tab.trace_rows(_result()["trace"])

    assert len(rows) == 1
    assert rows[0]["step"] == 1
    assert "search_budgets" in rows[0]["action"]


def test_component_rows_has_one_row_per_component() -> None:
    rows = tab.component_rows(_result()["estimate"])

    assert rows[0]["component"] == "Auth"
    assert rows[0]["hours"] == 230.0


def test_component_rows_of_no_estimate_is_empty() -> None:
    assert tab.component_rows(None) == []


# --- no recomputation ------------------------------------------------------


def test_the_rendered_cost_equals_the_payload_cost(monkeypatch) -> None:
    """The tab is a client: it must not reprice anything."""
    captured: dict = {}

    monkeypatch.setattr(tab.st, "caption", lambda text: captured.setdefault("text", text))

    tab.render_cost_line(_result())

    assert "0.00125" in captured["text"]


# --- render ---------------------------------------------------------------


def test_the_module_imports_without_a_streamlit_run() -> None:
    """Importing is the assertion: widget code must not execute at import time."""
    assert callable(tab.render_agent_tab)

def test_a_missing_reasoning_summary_is_stated_explicitly() -> None:
    rows = tab.trace_rows(
        {"steps": [{"step": 1, "reasoning_summary": None, "tool": "t",
                    "tool_args": {}, "observation": "o"}]}
    )

    assert "no reasoning summary" in rows[0]["reasoning"]


# --- error translation ------------------------------------------------------

def _http_error(status: int, body: dict) -> Exception:
    import httpx

    request = httpx.Request("POST", tab.estimate_url())
    response = httpx.Response(status, json=body, request=request)
    return httpx.HTTPStatusError(
        f"Client error '{status}'", request=request, response=response
    )


def test_a_short_transcript_explains_the_bound_instead_of_dumping_httpx() -> None:
    """The reported bug: a 50-character transcript produced a raw httpx repr."""
    exc = _http_error(
        422,
        {
            "detail": [
                {
                    "type": "string_too_short",
                    "loc": ["body", "transcript"],
                    "msg": "String should have at least 100 characters",
                    "input": "Una casa de madera de 3 pisos con alberca y jardin",
                    "ctx": {"min_length": 100},
                }
            ]
        },
    )

    message = tab.describe_api_error(exc)

    assert "too short" in message
    assert "50 characters" in message
    assert "at least 100" in message
    assert "full meeting transcript" in message
    # The raw transport text must not reach the user.
    assert "Unprocessable" not in message
    assert "Client error" not in message


def test_a_route_rejection_string_is_surfaced_verbatim() -> None:
    """An allow-list 422 carries a plain string, not a validation list."""
    exc = _http_error(
        422, {"detail": "model 'gpt-4' is not an allowed agent model."}
    )

    assert "not an allowed agent model" in tab.describe_api_error(exc)


def test_a_503_names_the_missing_key_and_the_fix() -> None:
    message = tab.describe_api_error(_http_error(503, {"detail": "no key"}))

    assert "OPENAI_API_KEY" in message
    assert "restart" in message.lower()


def test_a_502_says_the_run_failed_upstream() -> None:
    message = tab.describe_api_error(_http_error(502, {"detail": "upstream"}))

    assert "upstream" in message
    assert "No estimate was produced" in message


def test_an_unreachable_api_names_the_url() -> None:
    import httpx

    message = tab.describe_api_error(
        httpx.ConnectError("refused"), url="http://api:8000/v1/estimate/agent"
    )

    assert "Cannot reach" in message
    assert "http://api:8000/v1/estimate/agent" in message


def test_a_refusal_renders_the_reason_instead_of_a_generic_warning(monkeypatch) -> None:
    """No estimate means say why: a bare "stopped" leaves the user guessing."""
    captured: dict = {}
    monkeypatch.setattr(tab.st, "error", lambda text: captured.setdefault("error", text))
    monkeypatch.setattr(tab.st, "warning", lambda text: captured.setdefault("warning", text))
    monkeypatch.setattr(tab.st, "info", lambda text: captured.setdefault("info", text))
    monkeypatch.setattr(tab.st, "subheader", lambda text: None)
    monkeypatch.setattr(tab.st, "caption", lambda text: None)
    monkeypatch.setattr(tab.st, "markdown", lambda text: None)

    tab.render_result(
        {
            "estimate": None,
            "trace": {"steps": []},
            "stopped_reason": "out_of_scope",
            "message": "This transcript was not treated as a software project.",
        }
    )

    assert captured["error"] == "This transcript was not treated as a software project."
    assert "warning" not in captured
    assert "refused before any tool ran" in captured["info"]


def test_a_refusal_without_a_message_falls_back_to_the_generic_warning(monkeypatch) -> None:
    captured: dict = {}
    monkeypatch.setattr(tab.st, "error", lambda text: captured.setdefault("error", text))
    monkeypatch.setattr(tab.st, "warning", lambda text: captured.setdefault("warning", text))
    monkeypatch.setattr(tab.st, "info", lambda text: None)
    monkeypatch.setattr(tab.st, "subheader", lambda text: None)
    monkeypatch.setattr(tab.st, "caption", lambda text: None)

    tab.render_result(
        {"estimate": None, "trace": {"steps": []}, "stopped_reason": "no_final_estimate"}
    )

    assert "error" not in captured
    assert "without producing a structured estimate" in captured["warning"]


def test_render_error_is_wired_to_the_friendly_message(monkeypatch) -> None:
    captured: dict = {}
    monkeypatch.setattr(tab.st, "error", lambda text: captured.setdefault("error", text))
    monkeypatch.setattr(tab.st, "caption", lambda text: captured.setdefault("caption", text))

    exc = _http_error(
        422,
        {
            "detail": [
                {
                    "type": "string_too_short",
                    "loc": ["body", "transcript"],
                    "input": "x" * 50,
                    "msg": "String should have at least 100 characters",
                    "ctx": {"min_length": 100},
                }
            ]
        },
    )
    tab.render_error(exc)

    assert "too short" in captured["error"]
    assert captured["caption"] == "HTTP 422 from the estimator API."
