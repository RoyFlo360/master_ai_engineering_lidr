"""The supervisor tab body (spec 030) — the session's human-in-the-loop client.

A **client** of ``/v1/estimate/supervisor``: it starts a run, renders the routing history
(the supervisor's decisions, with the reason and whether the model or the fallback chose)
and the audit trail (who did what, including denied tool calls), shows the review card
when the run pauses, and resumes with approve / adjust / reject.

It recomputes nothing: every number is the API's. Importable and testable outside a
Streamlit run — the pure helpers are module functions and every widget call lives inside
``render_supervisor_tab``.
"""

from __future__ import annotations

import json
from os import getenv
from pathlib import Path
from typing import Any, Callable

from app.http_auth import service_auth_headers

API_BASE_URL = getenv("ESTIMATOR_API_BASE_URL", "http://localhost:8000").rstrip("/")

REPO_ROOT = Path(__file__).resolve().parent
SAMPLE_TRANSCRIPT = REPO_ROOT / "exercises" / "session-14" / "sample_transcript_edge_case.txt"
FALLBACK_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "demo_ciclo_completo.txt"

_DECISIONS = ("approve", "adjust", "reject")


def supervisor_url(base_url: str | None = None) -> str:
    return f"{(base_url or API_BASE_URL).rstrip('/')}/v1/estimate/supervisor"


def resume_url(base_url: str | None, estimation_id: str) -> str:
    return f"{supervisor_url(base_url)}/{estimation_id}/resume"


def state_url(base_url: str | None, estimation_id: str) -> str:
    return f"{supervisor_url(base_url)}/{estimation_id}/state"


def build_start_payload(transcript: str, estimation_id: str | None = None) -> dict[str, Any]:
    """The START body, omitting an empty estimation_id."""
    payload: dict[str, Any] = {"transcript": transcript}
    if estimation_id:
        payload["estimation_id"] = estimation_id
    return payload


def build_resume_payload(
    decision: str,
    *,
    overrides: dict[str, Any] | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """The RESUME body for one of the three verbs.

    An unknown decision raises rather than defaulting to approve — a typo must not ship an
    estimate.
    """
    if decision not in _DECISIONS:
        raise ValueError(f"unknown decision {decision!r}; expected one of {_DECISIONS}")
    payload: dict[str, Any] = {"decision": decision}
    if decision == "adjust" and overrides:
        payload["estimate_overrides"] = overrides
    if note:
        payload["note"] = note
    return payload


def summarise_run(body: dict[str, Any]) -> dict[str, Any]:
    """A compact summary of one run (reads the payload verbatim)."""
    estimate = body.get("estimate") or {}
    return {
        "estimation_id": body.get("estimation_id"),
        "state": body.get("state"),
        "status": body.get("status"),
        "confidence": body.get("confidence"),
        "total_hours": estimate.get("total_hours"),
        "components": len(body.get("components") or []),
        "matches": len(body.get("budget_matches") or []),
        "steps": len(body.get("routing_history") or []),
        "denials": len(body.get("privilege_violations") or []),
    }


def routing_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The supervisor's decisions, in order, with the reason and who decided."""
    return [
        {
            "step": r.get("step"),
            "agent": r.get("next_agent"),
            "source": r.get("source"),
            "reason": r.get("reason"),
        }
        for r in (body.get("routing_history") or [])
    ]


def contribution_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The audit trail. A denial is shouted, not buried: outcome reads ``DENIED``."""
    rows: list[dict[str, Any]] = []
    for c in body.get("agent_contributions") or []:
        outcome = c.get("outcome")
        rows.append(
            {
                "step": c.get("step"),
                "agent": c.get("agent"),
                "action": c.get("action"),
                "outcome": "DENIED" if outcome == "denied" else outcome,
                "summary": c.get("summary"),
            }
        )
    return rows


def pending_card(body: dict[str, Any]) -> dict[str, Any] | None:
    """The review card, or ``None`` when the run is not waiting for a person."""
    review = body.get("pending_review")
    if not review:
        return None
    return {
        "gate": review.get("gate"),
        "reasons": review.get("reasons") or [],
        "confidence": review.get("confidence"),
        "threshold": review.get("threshold"),
    }


def _detail_of(response: Any) -> str:
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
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


def describe_error(exc: BaseException, *, url: str | None = None) -> str:
    """One actionable message for a failed supervisor run — never a raw repr."""
    response = getattr(exc, "response", None)
    if response is None:
        target = url or supervisor_url()
        return (
            f"Cannot reach the estimator API at {target}. "
            "The stack may still be starting: run `docker compose ps` and wait until "
            "`api` reports Up, then try again."
        )
    status = getattr(response, "status_code", None)
    if status == 422:
        detail = _detail_of(response)
        return (
            "The request was rejected before the run started"
            + (f": {detail}." if detail else ".")
            + " The transcript must be at least 100 characters and the decision must be "
            "one of approve / adjust / reject."
        )
    if status == 409:
        detail = _detail_of(response)
        return (
            "There is no pending review for this estimation_id (HTTP 409"
            + (f": {detail}" if detail else "")
            + "). The run already completed, or it never paused."
        )
    if status == 503:
        return (
            "The API is running but could not build the SUPERVISOR graph at startup, so "
            "/v1/estimate/supervisor answers 503. Check `docker compose logs api` for "
            "`supervisor_graph_init_failed`."
        )
    if status == 502:
        return (
            "A supervisor agent failed upstream (a model provider returned an error). "
            "Retry in a moment; if it persists, check `docker compose logs api`."
        )
    detail = _detail_of(response)
    return (
        f"The supervisor run failed (HTTP {status})"
        + (f": {detail}" if detail else ".")
        + " See `docker compose logs api`."
    )


def default_transcript() -> str:
    for path in (SAMPLE_TRANSCRIPT, FALLBACK_TRANSCRIPT):
        try:
            return path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
    return ""


def initial_transcript(session_value: str | None = None) -> str:
    """The transcript to seed the text box with, as ONE string (never a list)."""
    return (session_value or default_transcript()).lstrip("\ufeff")


def _request(method: str, url: str, payload: dict[str, Any] | None, *, client: Any = None):
    if client is not None:
        response = (
            client.get(url, headers=service_auth_headers())
            if method == "GET"
            else client.post(url, json=payload, headers=service_auth_headers())
        )
        response.raise_for_status()
        return response.json()
    import httpx

    if method == "GET":
        response = httpx.get(url, timeout=900.0, headers=service_auth_headers())
    else:
        response = httpx.post(url, json=payload, timeout=900.0, headers=service_auth_headers())
    response.raise_for_status()
    return response.json()


def render_supervisor_tab(
    *,
    base_url: str | None = None,
    client: Any = None,
    poster: Callable[..., dict[str, Any]] | None = None,
    resumer: Callable[..., dict[str, Any]] | None = None,
    loader: Callable[..., dict[str, Any]] | None = None,
    exporter: Callable[..., Path] | None = None,
) -> None:
    """Render the tab: start a run, show routing + audit, review, resume.

    A completed run is saved automatically (once per estimation_id) and can be saved
    again with the button; a paused run is saved only on request, so an operator can
    keep the pause on disk without finishing it.
    """
    import streamlit as st

    st.caption(
        "Session 14 — a supervisor of specialised agents with a confidence-triggered "
        "human gate (POST /v1/estimate/supervisor)."
    )
    transcript = st.text_area(
        "Meeting transcript (≥ 100 characters)",
        value=initial_transcript(st.session_state.get("supervisor_transcript")),
        height=220,
        key="supervisor_transcript",
    )
    estimation_id = st.text_input(
        "estimation_id (optional, ≤ 128 chars)", key="supervisor_estimation_id"
    )

    if st.button("Start supervisor run", type="primary"):
        payload = build_start_payload(transcript, estimation_id or None)
        try:
            with st.spinner("Routing the supervisor…"):
                body = (poster or _post_start)(payload, base_url=base_url, client=client)
        except Exception as exc:  # noqa: BLE001
            st.error(describe_error(exc, url=supervisor_url(base_url)))
            return
        st.session_state["supervisor_run"] = body

    body = st.session_state.get("supervisor_run")
    if not body:
        if estimation_id and st.button("Open run"):
            try:
                with st.spinner(f"Loading run {estimation_id}…"):
                    body = (loader or _get_state)(estimation_id, base_url=base_url, client=client)
            except Exception as exc:  # noqa: BLE001
                st.error(describe_error(exc, url=state_url(base_url, estimation_id)))
                return
            st.session_state["supervisor_run"] = body
    if not body:
        return

    summary = summarise_run(body)
    st.subheader(f"Run {summary['estimation_id']} · {summary['state']}")
    col_hours, col_components, col_steps, col_denials = st.columns(4)
    col_hours.metric("Total hours", summary["total_hours"])
    col_components.metric("Components", summary["components"])
    col_steps.metric("Routing steps", summary["steps"])
    col_denials.metric("Denied calls", summary["denials"])

    routing = routing_rows(body)
    if routing:
        st.markdown("**Supervisor routing**")
        st.table(routing)

    trail = contribution_rows(body)
    if trail:
        st.markdown("**Audit trail**")
        st.table(trail)

    card = pending_card(body)
    if card:
        st.warning(f"Awaiting human review — gate `{card['gate']}`")
        for reason in card["reasons"]:
            st.markdown(f"- {reason}")
        if card["confidence"] is not None and card["threshold"] is not None:
            st.caption(f"confidence {card['confidence']} vs threshold {card['threshold']}")

        overrides_raw = st.text_area(
            "estimate_overrides (JSON, only for adjust)", value="", height=90,
            key="supervisor_overrides",
        )
        note = st.text_input("Reviewer note (optional)", key="supervisor_note")
        col_a, col_b, col_c = st.columns(3)
        action = None
        with col_a:
            if st.button("Approve"):
                action = "approve"
        with col_b:
            if st.button("Adjust & approve"):
                action = "adjust"
        with col_c:
            if st.button("Reject"):
                action = "reject"

        if action:
            overrides = None
            if action == "adjust" and overrides_raw.strip():
                try:
                    overrides = json.loads(overrides_raw)
                except json.JSONDecodeError as exc:
                    st.error(f"That is not valid JSON: {exc.msg}")
                    return
            try:
                payload = build_resume_payload(action, overrides=overrides, note=note or None)
            except ValueError as exc:
                st.error(str(exc))
                return
            try:
                with st.spinner("Resuming the run…"):
                    body = (resumer or _post_resume)(
                        body.get("estimation_id"), payload, base_url=base_url, client=client
                    )
            except Exception as exc:  # noqa: BLE001
                st.error(describe_error(exc, url=resume_url(base_url, body.get("estimation_id") or "")))
                return
            st.session_state["supervisor_run"] = body
            st.rerun()

    if body.get("state") == "completed":
        st.success(
            f"Run completed — status `{summary['status']}`, "
            f"{summary['total_hours']}h over {summary['components']} components."
        )

        # A finished run is a deliverable, so it lands on disk by itself. Rendering
        # happens on every rerun, so the guard is per estimation_id: one directory per
        # run, not one per redraw. The button below re-saves on demand (e.g. after an
        # edit) and is the only way to export a PAUSED run.
        estimation_key = summary["estimation_id"] or "run"
        if st.session_state.get("supervisor_saved_for") != estimation_key:
            try:
                run_dir = (exporter or export_run_bundle)(body)
            except Exception as exc:  # noqa: BLE001 — a write failure must not kill the tab
                st.error(f"Could not save the run bundle: {exc}")
            else:
                st.session_state["supervisor_saved_for"] = estimation_key
                st.success(f"Bundle saved to `{run_dir}`")
                st.caption(
                    "routing.jsonl · audit.jsonl · run_state.json · checkpoint.txt · logs.txt"
                )
    # A reviewer can also export a PAUSED run, or re-save a finished one whose file was
    # removed. A completed run has already been saved automatically above, so this is a
    # second, explicit copy rather than the only way in.
    if st.button("Save run bundle"):
        try:
            run_dir = (exporter or export_run_bundle)(body)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Could not save the run bundle: {exc}")
        else:
            st.success(f"Bundle saved to `{run_dir}`")


def export_run_bundle(body: dict[str, Any], *, export_root: Path | None = None) -> Path:
    """Write one run's bundle to disk and return its directory.

    The state lives in Postgres, but a checkpoint is not a deliverable: this writes what
    a reviewer can open after the browser session is gone.

    * ``routing.jsonl`` — one line per supervisor decision (who, why, which source);
    * ``audit.jsonl`` — one line per agent action, denials included;
    * ``run_state.json`` — the full run state exactly as the API returned it;
    * ``checkpoint.txt`` — id, state, status so a paused run can be resumed;
    * ``logs.txt`` — a readable rendering of the routing + audit trail.

    A tab writes files; the API never does. That is why this lives here.
    """
    from datetime import datetime

    root = Path(export_root) if export_root is not None else (REPO_ROOT / "exercises" / "session-14" / "runs")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    estimation_id = body.get("estimation_id") or "run"
    run_dir = root / f"{stamp}-{estimation_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    def _jsonl(name: str, rows: list[dict]) -> None:
        (run_dir / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows),
            encoding="utf-8",
        )

    _jsonl("routing.jsonl", body.get("routing_history") or [])
    _jsonl("audit.jsonl", body.get("agent_contributions") or [])
    (run_dir / "run_state.json").write_text(
        json.dumps(body, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )
    review = body.get("pending_review") or {}
    (run_dir / "checkpoint.txt").write_text(
        f"estimation_id: {estimation_id}\n"
        f"state: {body.get('state')}\n"
        f"status: {body.get('status')}\n"
        f"pending_review: {review.get('gate') or '-'}\n"
        f"thread_id: s14:{estimation_id}\n",
        encoding="utf-8",
    )

    summary = summarise_run(body)
    lines = [
        f"estimation_id : {estimation_id}",
        f"state         : {summary['state']} ({summary['status']})",
        f"confidence    : {summary['confidence']}",
        f"total         : {summary['total_hours']}h over {summary['components']} components",
        f"routing steps : {summary['steps']}   denied calls: {summary['denials']}",
        "",
        "routing:",
    ]
    lines += [
        f"  step {r['step']}: -> {r['agent']} [{r['source']}] {r['reason']}"
        for r in routing_rows(body)
    ] or ["  (none)"]
    lines += ["", "audit:"]
    lines += [
        f"  step {c['step']} {c['agent']} {c['action']} -> {c['outcome']}"
        for c in contribution_rows(body)
    ] or ["  (none)"]
    (run_dir / "logs.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return run_dir


def _post_start(payload: dict[str, Any], *, base_url: str | None, client: Any = None):
    return _request("POST", supervisor_url(base_url), payload, client=client)


def _get_state(estimation_id: str, *, base_url: str | None, client: Any = None):
    return _request("GET", state_url(base_url, estimation_id), None, client=client)


def _post_resume(
    estimation_id: str | None, payload: dict[str, Any], *, base_url: str | None, client: Any = None
):
    return _request("POST", resume_url(base_url, estimation_id or ""), payload, client=client)
