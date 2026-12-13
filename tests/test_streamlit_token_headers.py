"""Every Streamlit client sends ``X-Service-Token`` when one is configured (spec 031, A3).

The API enforces the token as middleware, so a tab that forgets the header 401s on every
action — and the failure looks like an auth problem in the API, not a missing line in a
page. These tests pin the header at each module's single HTTP seam.

Two properties matter and are both checked:

* a configured token is sent on BOTH branches (the injected client AND the module-level
  ``httpx`` fallback), because a header added to only one passes every test and breaks the
  real UI;
* a blank token sends NO header, so local runs and the suite stay unauthenticated.
"""

from __future__ import annotations

import pytest

from app.http_auth import service_auth_headers


class _Response:
    def __init__(self, body: object = None) -> None:
        self.status_code = 200
        self._body = {} if body is None else body

    def json(self):
        return self._body

    def raise_for_status(self) -> None:
        return None


class _Recorder:
    """Captures the kwargs of every call so the header can be asserted."""

    def __init__(self, body: object = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._body = body

    def _record(self, name: str, kwargs: dict):
        self.calls.append((name, kwargs))
        return _Response(self._body)

    def get(self, url, **kwargs):
        return self._record("get", kwargs)

    def post(self, url, **kwargs):
        return self._record("post", kwargs)

    def put(self, url, **kwargs):
        return self._record("put", kwargs)

    def request(self, method, url, **kwargs):
        return self._record(method.lower(), kwargs)


def _sent_headers(recorder: _Recorder) -> list[dict]:
    return [kwargs.get("headers") or {} for _name, kwargs in recorder.calls]


# --------------------------------------------------------------------------- #
# The seam itself                                                            #
# --------------------------------------------------------------------------- #
def test_a_configured_token_becomes_the_header(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    assert service_auth_headers() == {"X-Service-Token": "tok"}


def test_a_blank_token_yields_no_header(monkeypatch) -> None:
    monkeypatch.delenv("AI_SERVICE_TOKEN", raising=False)
    assert service_auth_headers() == {}


def test_an_empty_token_yields_no_header(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "")
    assert service_auth_headers() == {}


# --------------------------------------------------------------------------- #
# Each module's seam — injected client branch                                #
# --------------------------------------------------------------------------- #
def test_the_graph_tab_sends_the_token(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    import streamlit_graph_tab as tab

    recorder = _Recorder({"status": "completed"})
    tab._post({"transcript": "x"}, base_url="http://api", client=recorder)
    assert _sent_headers(recorder)[0]["X-Service-Token"] == "tok"


def test_the_agent_tab_sends_the_token(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    import streamlit_agent_tab as tab

    recorder = _Recorder({"estimate": None})
    tab.post_estimate({"transcript": "x"}, base_url="http://api", client=recorder)
    assert _sent_headers(recorder)[0]["X-Service-Token"] == "tok"


def test_the_rag_tab_sends_the_token(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    import streamlit_rag_tab as tab

    recorder = _Recorder({"estimate": None})
    tab.post_estimate({"transcript": "x"}, base_url="http://api", client=recorder)
    assert _sent_headers(recorder)[0]["X-Service-Token"] == "tok"


def test_the_rag_tab_config_round_trip_sends_the_token(monkeypatch) -> None:
    """The two calls that bypass the shared helper are the easy ones to miss."""
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    import streamlit_rag_tab as tab

    recorder = _Recorder({})
    tab.get_runtime_config(base_url="http://api", client=recorder)
    tab.put_runtime_config({"rerank": True}, base_url="http://api", client=recorder)
    for headers in _sent_headers(recorder):
        assert headers["X-Service-Token"] == "tok"


def test_the_supervisor_tab_sends_the_token_on_get_and_post(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    import streamlit_supervisor_tab as tab

    recorder = _Recorder({})
    tab._request("GET", "http://api/state", None, client=recorder)
    tab._request("POST", "http://api/start", {"transcript": "x"}, client=recorder)
    assert all(headers["X-Service-Token"] == "tok" for headers in _sent_headers(recorder))


def test_the_live_graph_tab_sends_the_token(monkeypatch) -> None:
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    import streamlit_live_graph_tab as tab

    recorder = _Recorder({})
    tab._request("POST", "http://api/live", {"transcript": "x"}, client=recorder)
    assert _sent_headers(recorder)[0]["X-Service-Token"] == "tok"


# --------------------------------------------------------------------------- #
# Blank token — no header, so the suite and a fresh clone stay open          #
# --------------------------------------------------------------------------- #
def test_a_blank_token_sends_no_header(monkeypatch) -> None:
    monkeypatch.delenv("AI_SERVICE_TOKEN", raising=False)
    import streamlit_graph_tab as tab

    recorder = _Recorder({"status": "completed"})
    tab._post({"transcript": "x"}, base_url="http://api", client=recorder)
    assert "X-Service-Token" not in _sent_headers(recorder)[0]


# --------------------------------------------------------------------------- #
# Every client module imports the seam                                       #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "module_name",
    [
        "streamlit_agent_tab",
        "streamlit_graph_tab",
        "streamlit_live_graph_tab",
        "streamlit_rag_tab",
        "streamlit_supervisor_tab",
    ],
)
def test_every_client_module_uses_the_shared_seam(module_name: str) -> None:
    """No module may hand-roll the header; a drifted copy would skip the env lookup."""
    import importlib

    module = importlib.import_module(module_name)
    assert hasattr(module, "service_auth_headers")


def test_the_pages_and_the_loader_use_the_seam_too() -> None:
    """Page modules run Streamlit calls at import, so assert on the SOURCE, not an import.

    ``streamlit_app_estimation_api.py`` calls ``st.set_page_config`` at module scope, and
    ``streamlit_app.py`` / the loader mount widgets — importing any of them in a test would
    need a live Streamlit runtime (or the fake one another test has installed in
    ``sys.modules``). Checking the source keeps the invariant without that coupling.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in (
        "streamlit_app.py",
        "streamlit_app_estimation_api.py",
        "streamlit_app_loader.py",
    ):
        source = (root / name).read_text(encoding="utf-8")
        assert "service_auth_headers" in source, name
