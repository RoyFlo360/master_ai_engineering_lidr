"""Contract tests for the Session-11 ``streamlit_rag_tab`` module.

The tab is a *client* surface: it must be testable without a Streamlit runtime, so
its two decisions are pure functions:

* ``build_request_payload`` — exactly the non-``None`` fields the endpoint
  accepts, and a blank transcript rejected before a request is made;
* ``summarise_report`` — the per-response citation summary the UI shows, with
  ``ok = dangling_lines == 0 and not dangling_citations``.

Importing the module must not touch a Streamlit widget: the page-level side
effects live in ``streamlit_app_loader.py``, which calls ``render_rag_tab``.

Hermetic: no Streamlit runtime, no HTTP, no network.
"""

from __future__ import annotations

import importlib
import sys
import types

import pytest

MODULE_NAME = "streamlit_rag_tab"

TRANSCRIPT = (
    "Discovery workshop with the client's operations team. We agreed to build an "
    "OAuth 2.0 authentication backend with PKCE, refresh-token rotation and RBAC "
    "for three roles. The client is a mid-size insurer; the stack is Python and "
    "PostgreSQL, delivery during 2024."
)


# --- module resolution ------------------------------------------------------


def tab_module():
    try:
        return importlib.import_module(MODULE_NAME)
    except ModuleNotFoundError as exc:
        if exc.name == MODULE_NAME:
            pytest.fail(f"{MODULE_NAME}.py does not exist yet")
        raise


def report_payload(**overrides) -> dict:
    payload = {
        "total_lines": 3,
        "grounded_lines": 1,
        "dangling_lines": 1,
        "insufficient_lines": 1,
        "verified_citations": 2,
        "dangling_citations": [999],
        "lines": [
            {
                "module": "Authentication",
                "component": "OAuth 2.0 flow",
                "status": "grounded",
                "cited_chunk_ids": [1],
                "dangling_chunk_ids": [],
            },
            {
                "module": "Authentication",
                "component": "Token rotation",
                "status": "dangling",
                "cited_chunk_ids": [999],
                "dangling_chunk_ids": [999],
            },
            {
                "module": "Authentication",
                "component": "PKCE device flow",
                "status": "insufficient",
                "cited_chunk_ids": [],
                "dangling_chunk_ids": [],
            },
        ],
        "has_dangling": True,
    }
    payload.update(overrides)
    return payload


# --- build_request_payload --------------------------------------------------


def test_the_default_payload_carries_only_transcript_and_top_k() -> None:
    module = tab_module()

    payload = module.build_request_payload(TRANSCRIPT)

    assert payload == {"transcript": TRANSCRIPT, "top_k": 5}


def test_the_payload_includes_every_supplied_override() -> None:
    module = tab_module()

    payload = module.build_request_payload(
        TRANSCRIPT,
        top_k=3,
        search_mode="hybrid",
        rerank=True,
        idempotency_key="ui-turn-001",
    )

    assert payload == {
        "transcript": TRANSCRIPT,
        "top_k": 3,
        "search_mode": "hybrid",
        "rerank": True,
        "idempotency_key": "ui-turn-001",
    }


def test_falsey_but_meaningful_overrides_are_kept() -> None:
    """``rerank=False`` is a decision, not an omission; only ``None`` is dropped."""
    module = tab_module()

    payload = module.build_request_payload(TRANSCRIPT, rerank=False)

    assert payload == {"transcript": TRANSCRIPT, "top_k": 5, "rerank": False}


@pytest.mark.parametrize("transcript", ["", "   ", "\n\t "])
def test_a_blank_transcript_is_rejected_before_a_request(transcript: str) -> None:
    module = tab_module()

    with pytest.raises(ValueError):
        module.build_request_payload(transcript)


# --- numbered_history -------------------------------------------------------


def test_the_newest_run_is_rendered_first_and_keeps_the_highest_number() -> None:
    """Newest at the top, but the number still names the run it always named.

    The operator asked for the latest estimate at the top of the list; renumbering
    on the way would make "Estimate 1" mean the newest run and make two screenshots
    of one session disagree.
    """
    module = tab_module()
    history = [
        {"transcript": "first brief", "body": {"estimate": {}}},
        {"transcript": "second brief", "body": {"estimate": {}}},
        {"transcript": "third brief", "body": {"estimate": {}}},
    ]

    ordered = module.numbered_history(history)

    assert [number for number, _entry in ordered] == [3, 2, 1]
    assert [entry["transcript"] for _number, entry in ordered] == [
        "third brief",
        "second brief",
        "first brief",
    ]


def test_numbered_history_of_one_run_is_that_run() -> None:
    module = tab_module()
    entry = {"transcript": "only brief", "body": {}}

    assert module.numbered_history([entry]) == [(1, entry)]


def test_numbered_history_of_no_runs_is_empty() -> None:
    assert tab_module().numbered_history([]) == []


def test_numbered_history_does_not_mutate_the_stored_history() -> None:
    """Session state holds the chronological list; the display order is derived."""
    module = tab_module()
    history = [{"transcript": str(n)} for n in range(3)]
    before = list(history)

    module.numbered_history(history)

    assert history == before


# --- summarise_report -------------------------------------------------------


def test_summarise_report_copies_the_counters_and_reports_not_ok() -> None:
    module = tab_module()

    summary = module.summarise_report(report_payload())

    assert summary == {
        "total_lines": 3,
        "grounded_lines": 1,
        "dangling_lines": 1,
        "insufficient_lines": 1,
        "verified_citations": 2,
        "dangling_citations": [999],
        "ok": False,
    }


def test_summarise_report_is_ok_with_insufficient_lines_but_no_dangling() -> None:
    module = tab_module()

    summary = module.summarise_report(
        report_payload(
            dangling_lines=0,
            dangling_citations=[],
            grounded_lines=2,
            has_dangling=False,
        )
    )

    assert summary["ok"] is True
    assert summary["insufficient_lines"] == 1
    assert set(summary) == {
        "total_lines",
        "grounded_lines",
        "dangling_lines",
        "insufficient_lines",
        "verified_citations",
        "dangling_citations",
        "ok",
    }


def test_summarise_report_is_not_ok_when_only_the_citation_list_is_dangling() -> None:
    module = tab_module()

    summary = module.summarise_report(
        report_payload(dangling_lines=0, dangling_citations=[999], has_dangling=False)
    )

    assert summary["ok"] is False


# --- import surface ---------------------------------------------------------


class _SpyStreamlit(types.ModuleType):
    """A stand-in for ``streamlit`` that records calls instead of rendering.

    Attribute *access* is harmless — ``from streamlit import tabs`` is not a
    widget — so only an actual call is recorded and asserted against.
    """

    def __init__(self) -> None:
        super().__init__("streamlit")
        self.accessed: list[str] = []
        self.called: list[str] = []

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        self.accessed.append(name)

        def _record(*args, **kwargs):
            self.called.append(name)
            return None

        return _record


def test_importing_the_module_executes_no_streamlit_widget() -> None:
    """``import streamlit_rag_tab`` must be safe outside a Streamlit run."""
    spy = _SpyStreamlit()

    saved_streamlit = sys.modules.get("streamlit")
    saved_module = sys.modules.pop(MODULE_NAME, None)
    sys.modules["streamlit"] = spy
    try:
        module = importlib.import_module(MODULE_NAME)
    finally:
        if saved_streamlit is None:
            sys.modules.pop("streamlit", None)
        else:
            sys.modules["streamlit"] = saved_streamlit
        sys.modules.pop(MODULE_NAME, None)
        if saved_module is not None:
            sys.modules[MODULE_NAME] = saved_module

    assert spy.called == [], f"streamlit widgets ran at import time: {spy.called}"
    assert callable(module.render_rag_tab)


def test_render_rag_tab_exists_and_is_callable() -> None:
    module = tab_module()

    assert callable(module.render_rag_tab)
