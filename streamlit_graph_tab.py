"""The estimation-graph tab body (Session 13).

A **client** of ``POST /v1/estimate/graph``: it renders the estimate, the node
trace, the Mermaid topology and the status, and it writes the run bundle into
``exercises/session-13/runs/`` after each run. It recomputes nothing (spec 023's
rule) — every number comes from the API response.

Importable and testable outside a Streamlit run: the pure helpers are module
functions and all widget calls live inside ``render_graph_tab``. ``client`` and
``poster`` are injectable so a test drives the render with a fake.
"""

from __future__ import annotations

from datetime import datetime
from os import getenv
from pathlib import Path
from typing import Any, Callable

from app.http_auth import service_auth_headers

API_BASE_URL = getenv("ESTIMATOR_API_BASE_URL", "http://localhost:8000").rstrip("/")

REPO_ROOT = Path(__file__).resolve().parent
SAMPLE_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "sample_transcript_complex.txt"
EXPORT_ROOT = REPO_ROOT / "exercises" / "session-13" / "runs"


def graph_url(base_url: str | None = None) -> str:
    base = (base_url or API_BASE_URL).rstrip("/")
    return f"{base}/v1/estimate/graph"


def build_graph_payload(transcript: str, estimation_id: str | None = None) -> dict[str, Any]:
    """The request body for the graph route (empty estimation_id omitted)."""
    payload: dict[str, Any] = {"transcript": transcript}
    if estimation_id:
        payload["estimation_id"] = estimation_id
    return payload


def summarise_run(body: dict[str, Any]) -> dict[str, Any]:
    """A compact summary of one run for the header."""
    return {
        "estimation_id": body.get("estimation_id"),
        "status": body.get("status"),
        "checkpointer": body.get("checkpointer"),
        "duration_ms": body.get("duration_ms"),
        "requirements": len(body.get("requirements") or []),
        "components": len(body.get("components") or []),
        "matches": len(body.get("budget_matches") or []),
        "errors": len(body.get("errors") or []),
        "total_hours": (body.get("estimate") or {}).get("total_hours"),
    }


def node_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The per-node trace rows, in order."""
    return [
        {"node": e.get("node"), "message": e.get("message")}
        for e in (body.get("node_events") or [])
    ]


def component_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The estimate's component rows (name / hours / rationale)."""
    estimate = body.get("estimate") or {}
    rows = []
    for component in estimate.get("components") or []:
        hours = component.get("estimated_hours")
        rows.append(
            {
                "component": component.get("name"),
                "hours": hours if hours is not None else "unbudgeted",
                "rationale": component.get("rationale", ""),
            }
        )
    return rows


def mermaid_of(body: dict[str, Any]) -> str:
    """The Mermaid topology the API returned for the run."""
    return body.get("graph_mermaid") or ""


def _detail_of(response: Any) -> str:
    """The API's ``detail`` as a readable string (FastAPI's 422 shape included)."""
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 — a non-JSON body is not worth raising over
        return ""
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = []
        for item in detail:
            if isinstance(item, dict):
                loc = ".".join(str(p) for p in item.get("loc") or [] if p != "body")
                parts.append(f"{loc}: {item.get('msg', 'invalid')}" if loc else str(item.get("msg")))
            else:
                parts.append(str(item))
        return "; ".join(parts)
    return ""


def describe_graph_error(exc: BaseException, *, url: str | None = None) -> str:
    """One actionable message for a failed graph run.

    The tab is the only place a user sees the API's answer, so a raw repr
    (``[Errno 111] Connection refused``, ``Client error '422 ...' for url ...``)
    states neither the cause nor the next step — that is the bug Session 12 fixed
    in the agent tab. Each branch below names both. The status stays visible in the
    Streamlit log and in ``docker compose logs api``.

    The status meanings here are the graph route's, and they differ from the
    agent's: **503 means the graph could not be built at startup**, not a missing
    OpenAI key.
    """
    response = getattr(exc, "response", None)
    if response is None:
        target = url or graph_url()
        return (
            f"Cannot reach the estimator API at {target}. "
            "The stack may still be starting: run `docker compose ps` and wait until "
            "`api` reports Up, then try again."
        )

    status = getattr(response, "status_code", None)
    if status == 422:
        detail = _detail_of(response)
        return (
            "The request was rejected before the graph ran"
            + (f": {detail}." if detail else ".")
            + " The transcript must be at least 100 characters."
        )
    if status == 503:
        return (
            "The API is running but could not build the estimation graph at startup, "
            "so /v1/estimate/graph answers 503. Check `docker compose logs api` for "
            "`graph_init_failed` and confirm Postgres is healthy."
        )
    if status == 502:
        return (
            "A graph node failed upstream (a model provider returned an error), so no "
            "estimate was produced. Retry in a moment; if it persists, check "
            "`docker compose logs api`."
        )
    if status == 500:
        return (
            "The API failed while running the graph, so no estimate was produced. "
            "Check `docker compose logs api` for the traceback."
        )
    detail = _detail_of(response)
    return (
        f"The graph run failed (HTTP {status})"
        + (f": {detail}" if detail else ".")
        + " See `docker compose logs api`."
    )


def default_transcript() -> str:
    """The bundled sample transcript, decoded BOM-free.

    ``utf-8-sig`` strips a leading BOM: the fixture is a copy of the Session-12 kit
    file, which carries one. Left in, that ``\ufeff`` would become the first
    character of the transcript and be sent to the API.
    """
    try:
        return SAMPLE_TRANSCRIPT.read_text(encoding="utf-8-sig")
    except OSError:
        return ""


def initial_transcript(session_value: str | None = None) -> str:
    """The transcript to seed the text box with, as ONE string.

    Text, not a list. A ``list(str)`` is a list of characters, which is exactly what
    the widget rendered before this helper existed.
    """
    value = session_value or default_transcript()
    return value.lstrip("\ufeff")


def _post(payload: dict[str, Any], *, base_url: str | None, client: Any = None) -> dict[str, Any]:
    url = graph_url(base_url)
    if client is not None:
        response = client.post(url, json=payload, headers=service_auth_headers())
        response.raise_for_status()
        return response.json()
    import httpx

    response = httpx.post(url, json=payload, timeout=120.0, headers=service_auth_headers())
    response.raise_for_status()
    return response.json()


def export_bundle(body: dict[str, Any], *, export_root: Path | None = None) -> Path:
    """Write the run bundle for ``body`` and return the run directory."""
    from app.domain.graph.artifacts import write_bundle

    root = export_root or EXPORT_ROOT
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    estimation_id = body.get("estimation_id") or "run"
    run_dir = Path(root) / f"{stamp}-{estimation_id}"
    state = {
        "estimation_id": body.get("estimation_id"),
        "status": body.get("status"),
        "requirements": body.get("requirements") or [],
        "components": body.get("components") or [],
        "budget_matches": body.get("budget_matches") or [],
        "estimate": body.get("estimate"),
        "errors": body.get("errors") or [],
        "events": body.get("node_events") or [],
    }
    meta = {
        "checkpointer": body.get("checkpointer"),
        "duration_ms": body.get("duration_ms"),
        "log": "\n".join(
            f"{e.get('node')}: {e.get('message')}" for e in (body.get("node_events") or [])
        )
        + "\n",
    }
    write_bundle(run_dir, state, meta)
    return run_dir


def render_graph_tab(
    *,
    base_url: str | None = None,
    client: Any = None,
    poster: Callable[..., dict[str, Any]] | None = None,
    export: bool = True,
) -> None:
    """Render the graph tab: a transcript box, a Run button, and the run view."""
    import streamlit as st

    st.caption("Session 13 — the estimation flow as a LangGraph graph (POST /v1/estimate/graph).")
    transcript = st.text_area(
        "Meeting transcript (≥ 100 characters)",
        value=initial_transcript(st.session_state.get("graph_transcript")),
        height=220,
        key="graph_transcript",
    )
    estimation_id = st.text_input("estimation_id (optional, ≤ 128 chars)", key="graph_estimation_id")

    if not st.button("Run graph", type="primary"):
        return

    payload = build_graph_payload(transcript, estimation_id or None)
    try:
        if poster is not None:
            body = poster(payload, base_url=base_url, client=client)
        else:
            body = _post(payload, base_url=base_url, client=client)
    except Exception as exc:  # noqa: BLE001 — surface the failure, never crash the tab
        st.error(describe_graph_error(exc, url=graph_url(base_url)))
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status is not None:
            st.caption(f"HTTP {status}")
        return

    summary = summarise_run(body)
    st.subheader(f"Run {summary['estimation_id']}")
    st.caption(
        f"status: {summary['status']} · checkpointer: {summary['checkpointer']} · "
        f"{summary['duration_ms']} ms · total {summary['total_hours']}h"
    )

    rows = component_rows(body)
    if rows:
        st.table(rows)

    trace = node_rows(body)
    if trace:
        st.markdown("**Node trace**")
        st.table(trace)

    mermaid = mermaid_of(body)
    if mermaid:
        st.markdown("**Graph**")
        st.code(mermaid, language="mermaid")

    errors = body.get("errors") or []
    if errors:
        st.warning("Issues:\n" + "\n".join(f"- {e}" for e in errors))

    if export:
        try:
            run_dir = export_bundle(body)
            st.caption(f"Run bundle written to {run_dir}")
        except Exception as exc:  # noqa: BLE001 — export must not hide the result
            st.caption(f"(could not write the run bundle: {exc})")
