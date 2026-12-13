"""The live-estimation-graph tab body (Track L, L6).

A **client** of ``/v1/estimate/graph/live``: it starts a run, renders the run state,
and — the whole point of the session — surfaces the human-review pause with the three
decisions (approve / adjust / reject) and resumes from the checkpoint.

It recomputes nothing: every number comes from the API response (spec 027's rule).
Importable and testable outside a Streamlit run: the pure helpers are module functions
and every widget call lives inside ``render_live_graph_tab``.

This is the sixth tab. The fifth (``streamlit_graph_tab``) still drives the pre-work
``POST /v1/estimate/graph``; the two contracts are different and both stay live.
"""

from __future__ import annotations

import json
from os import getenv
from pathlib import Path
from typing import Any, Callable

from app.http_auth import service_auth_headers

API_BASE_URL = getenv("ESTIMATOR_API_BASE_URL", "http://localhost:8000").rstrip("/")

REPO_ROOT = Path(__file__).resolve().parent
LIVE_SAMPLE_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "demo_ciclo_completo.txt"
FALLBACK_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "sample_transcript_complex.txt"

#: Where a saved run lands: the SESSION-13 folder, because that is the flow that ran.
#: (Session 14 has its own kit folder once its supervisor flow exists.)
EXPORT_ROOT = REPO_ROOT / "exercises" / "session-13" / "runs"

#: The three verbs the resume route accepts. A typo must not silently approve.
_RESUME_ACTIONS = ("approve", "adjust", "reject")

#: A resume runs the fan-out and the analysis agent; minutes, not seconds.
LIVE_TIMEOUT_S = 900.0


def live_url(base_url: str | None = None) -> str:
    base = (base_url or API_BASE_URL).rstrip("/")
    return f"{base}/v1/estimate/graph/live"


def resume_url(base_url: str | None, estimation_id: str) -> str:
    base = (base_url or API_BASE_URL).rstrip("/")
    return f"{base}/v1/estimate/graph/live/{estimation_id}/resume"


def state_url(base_url: str | None, estimation_id: str) -> str:
    base = (base_url or API_BASE_URL).rstrip("/")
    return f"{base}/v1/estimate/graph/live/{estimation_id}/state"


def parse_run_id(value: str | None) -> str | None:
    """A run id from a pasted id or a pasted route URL; ``None`` when there is none.

    A reviewer usually has the id from the log or from the URL bar, not from
    ``st.session_state`` — which a Streamlit restart wipes.
    """
    text = (value or "").strip()
    if not text:
        return None
    if "/graph/live/" in text:
        text = text.split("/graph/live/", 1)[1]
    text = text.split("/", 1)[0].split("?", 1)[0].strip()
    return text or None


def build_live_payload(transcript: str, estimation_id: str | None = None) -> dict[str, Any]:
    """The START body, omitting an empty estimation_id."""
    payload: dict[str, Any] = {"transcript": transcript}
    if estimation_id:
        payload["estimation_id"] = estimation_id
    return payload


def build_resume_payload(
    action: str,
    *,
    gate: str = "final_review",
    overrides: dict[str, Any] | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """The RESUME body for one of the three verbs, shaped for the PENDING GATE.

    The two gates read different keys, and getting this wrong is not cosmetic: gate 1
    (`structure_review`) reads ``approved`` and falls back to the proposed structure
    when it is missing, so a payload carrying only ``validated`` turns a human
    **reject** into a silent approve. Gate 2 (`final_review`) reads ``validated``.

    An unknown action raises rather than defaulting to approve — a typo must not ship
    an estimate.
    """
    if action not in _RESUME_ACTIONS:
        raise ValueError(f"unknown resume action {action!r}; expected one of {_RESUME_ACTIONS}")

    if gate == "structure_review":
        decision: dict[str, Any] = {"approved": action != "reject"}
        if action == "adjust" and overrides:
            # Gate 1 reads ``decision["modules"]``. ``estimate_overrides`` is ignored
            # there, so sending it would silently resume with the proposed tree.
            if isinstance(overrides, list):
                decision["modules"] = overrides
            elif isinstance(overrides, dict) and overrides.get("modules") is not None:
                decision["modules"] = overrides["modules"]
            else:
                raise ValueError(
                    'a structure review expects {"modules": [...]} or the modules list'
                )
    elif gate == "final_review":
        decision = {"validated": action != "reject"}
        if action == "adjust" and overrides:
            decision["estimate_overrides"] = overrides
    else:
        raise ValueError(f"unknown gate {gate!r}")

    if note:
        decision["note"] = note
    return {"decision": decision}


def summarise_run(body: dict[str, Any]) -> dict[str, Any]:
    """A compact summary of one run for the header (reads the payload verbatim)."""
    estimate = body.get("estimate") or {}
    modules = estimate.get("modules") or []
    proposal = body.get("proposal") or {}
    gate = body.get("pending_gate") or {}
    structure = (gate.get("payload") or {}).get("structure") or body.get("structure") or {}
    structure_modules = structure.get("modules") or []
    return {
        "estimation_id": body.get("estimation_id"),
        "state": body.get("state"),
        "status": body.get("status"),
        "complexity": body.get("complexity") or (gate.get("payload") or {}).get("complexity"),
        "total_hours": estimate.get("total_hours"),
        "confidence": estimate.get("confidence"),
        "modules": len(modules),
        "tasks": sum(len(m.get("tasks") or []) for m in modules),
        # At gate 1 there is no estimate yet; the structure is what is on the table.
        "structure_modules": len(structure_modules),
        "structure_tasks": sum(len(m.get("tasks") or []) for m in structure_modules),
        "proposal_title": proposal.get("title"),
        "errors": len(body.get("errors") or []),
    }


def structure_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per PROPOSED task, for the gate-1 review.

    Gate 1 asks a human to approve a module→task tree that has no hours yet, so this
    reads `pending_gate.payload.structure` (or the run's `structure`), never `estimate`.
    """
    gate = body.get("pending_gate") or {}
    structure = (gate.get("payload") or {}).get("structure") or body.get("structure") or {}
    rows: list[dict[str, Any]] = []
    for module in structure.get("modules") or []:
        tasks = module.get("tasks") or []
        if not tasks:
            rows.append(
                {"module": module.get("name"), "task": "(no tasks)", "description": ""}
            )
            continue
        for task in tasks:
            rows.append(
                {
                    "module": module.get("name"),
                    "task": task.get("name"),
                    "description": task.get("description") or "",
                }
            )
    return rows


def final_report(body: dict[str, Any]) -> dict[str, Any] | None:
    """The finished estimate, once there is one — the deliverable of the whole flow.

    ``None`` before an estimate exists (gate 1). The tab renders this for a run paused
    at gate 2 (where it IS what is under review) and for a completed run (where it is
    the report the reviewer kept). Tying it to the gate-2 interrupt was a bug:
    completion has no interrupt, so the table vanished at exactly the wrong moment.
    """
    estimate = body.get("estimate") or {}
    modules = estimate.get("modules") or []
    if not modules:
        return None
    rows = module_rows(body)
    grounded = sum(1 for r in rows if r["grounded"] == "yes")
    report = body.get("analysis_report") or {}
    return {
        "rows": rows,
        "modules": len(modules),
        "tasks": len(rows),
        "grounded": grounded,
        "ungrounded": len(rows) - grounded,
        "total_hours": estimate.get("total_hours"),
        "confidence": estimate.get("confidence"),
        "grounded_task_ratio": estimate.get("grounded_task_ratio"),
        "reliability": report.get("summary"),
        "proposal_title": (body.get("proposal") or {}).get("title"),
        "status": body.get("status"),
        "errors": body.get("errors") or [],
    }


def weak_point_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The reliability report's soft spots, one row each (empty when there are none)."""
    report = body.get("analysis_report") or {}
    return [
        {
            "area": point.get("area"),
            "issue": point.get("issue"),
            "severity": point.get("severity"),
        }
        for point in (report.get("weak_points") or [])
    ]


def module_groups(body: dict[str, Any]) -> list[dict[str, Any]]:
    """One group per module, with a subtotal — an estimate is read by module."""
    groups: list[dict[str, Any]] = []
    for module in (body.get("estimate") or {}).get("modules") or []:
        tasks = module.get("tasks") or []
        hours = sum(t.get("estimated_hours") or 0 for t in tasks)
        groups.append(
            {
                "name": module.get("name"),
                "hours": hours,
                "tasks": len(tasks),
                "grounded": sum(1 for t in tasks if t.get("has_match")),
                "items": [
                    {
                        "task": t.get("name"),
                        "hours": t.get("estimated_hours"),
                        "reliability": t.get("reliability"),
                        "grounded": bool(t.get("has_match")),
                        "description": t.get("description") or "",
                    }
                    for t in tasks
                ],
            }
        )
    return groups


def report_headline(body: dict[str, Any]) -> dict[str, Any]:
    """The numbers a reader checks first, for the header of the estimation."""
    estimate = body.get("estimate") or {}
    report = final_report(body) or {}
    return {
        "total_hours": estimate.get("total_hours"),
        "modules": len(estimate.get("modules") or []),
        "tasks": report.get("tasks", 0),
        "grounded": report.get("grounded", 0),
        "ungrounded": report.get("ungrounded", 0),
        "ratio": estimate.get("grounded_task_ratio"),
        "confidence": estimate.get("confidence"),
        "status": body.get("status"),
        "complexity": body.get("complexity"),
    }


def estimate_markdown(body: dict[str, Any]) -> str:
    """The estimation as a Markdown document — the form a client actually reads.

    Hours are the only unit. An ungrounded task says so instead of showing 0 h, so a
    reader cannot mistake "no analogue" for "free".
    """
    head = report_headline(body)
    groups = module_groups(body)
    reliability = (body.get("analysis_report") or {}).get("summary") or ""

    lines = [
        "# Estimation",
        "",
        f"**{head['total_hours']} h** over {head['modules']} modules and "
        f"{head['tasks']} tasks  ·  confidence **{head['confidence']}**  ·  "
        f"grounded {head['grounded']}/{head['tasks']}"
        + (f" (ratio {head['ratio']})" if head["ratio"] is not None else "")
        + (f"  ·  status **{head['status']}**" if head["status"] else ""),
        "",
    ]
    for group in groups:
        lines += [f"## {group['name']} — {group['hours']} h", ""]
        for item in group["items"]:
            if item["hours"] is None:
                detail = "no historical analog (ungrounded — needs review)"
            else:
                detail = f"{item['hours']} h"
                if item["reliability"] is not None:
                    detail += f", reliability {item['reliability']}"
            lines.append(f"- **{item['task']}** — {detail}")
            if item["description"]:
                lines.append(f"  {item['description']}")
        lines.append("")

    if reliability:
        lines += ["## Reliability", "", reliability, ""]
    weak = weak_point_rows(body)
    if weak:
        lines += ["### Weak points", ""]
        lines += [f"- **{w['area']}** ({w['severity']}): {w['issue']}" for w in weak]
        lines.append("")
    proposal = (body.get("proposal") or {}).get("body_markdown")
    if proposal:
        lines += ["## Commercial proposal", "", proposal, ""]
    return "\n".join(lines).rstrip() + "\n"


def review_subject(body: dict[str, Any]) -> dict[str, Any] | None:
    """What the pending gate is asking a human to decide on.

    Two gates, two subjects: gate 1 reviews the proposed STRUCTURE, gate 2 reviews the
    ESTIMATE. A client that renders one for the other shows the reviewer nothing.
    """
    card = pending_review(body)
    if card is None:
        return None
    if card["gate"] == "structure_review":
        rows = structure_rows(body)
        return {
            "kind": "structure",
            "modules": len({r["module"] for r in rows}),
            "tasks": len(rows),
        }
    estimate = body.get("estimate") or {}
    modules = estimate.get("modules") or []
    return {
        "kind": "estimate",
        "total_hours": estimate.get("total_hours"),
        "tasks": sum(len(m.get("tasks") or []) for m in modules),
    }


def pending_review(body: dict[str, Any]) -> dict[str, Any] | None:
    """The pause card, or ``None`` when the run is not waiting for a person."""
    gate = body.get("pending_gate")
    if not gate:
        return None
    payload = gate.get("payload") or {}
    return {
        "gate": gate.get("gate"),
        "reasons": payload.get("reasons") or [],
        "confidence": payload.get("confidence"),
        "threshold": payload.get("threshold"),
    }


def module_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per task, with its hours and whether it grounded."""
    rows: list[dict[str, Any]] = []
    for module in (body.get("estimate") or {}).get("modules") or []:
        for task in module.get("tasks") or []:
            hours = task.get("estimated_hours")
            rows.append(
                {
                    "module": module.get("name"),
                    "task": task.get("name"),
                    "hours": hours,
                    "grounded": "yes" if task.get("has_match") else "NO MATCH",
                }
            )
    return rows


def activity_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The per-agent feed, in arrival order."""
    return [
        {"node": e.get("node"), "label": e.get("label"), "message": e.get("message")}
        for e in (body.get("activity") or [])
    ]


def _detail_of(response: Any) -> str:
    """FastAPI's ``detail`` as a readable string (the 422 list shape included)."""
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


def describe_live_error(exc: BaseException, *, url: str | None = None) -> str:
    """One actionable message for a failed live run — never a raw repr.

    The meanings differ from the other tabs and are easy to confuse: **503 means the
    LIVE graph failed to build at startup**, not a missing provider key; **409 means
    nothing is pending**, so a resume is not legal.
    """
    response = getattr(exc, "response", None)
    if response is None:
        target = url or live_url()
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
            + " The transcript must be at least 100 characters."
        )
    if status == 409:
        detail = _detail_of(response)
        return (
            "There is nothing pending for this estimation_id (HTTP 409"
            + (f": {detail}" if detail else "")
            + "). The run already completed, or it never paused — resume only while "
            "the state reads `paused`."
        )
    if status == 503:
        return (
            "The API is running but could not build the LIVE estimation graph at "
            "startup, so /v1/estimate/graph/live answers 503. Check "
            "`docker compose logs api` for `live_graph_init_failed` and confirm "
            "Postgres is healthy."
        )
    if status == 502:
        return (
            "A live-graph node failed upstream (a model provider returned an error), so "
            "no estimate was produced. Retry in a moment; if it persists, check "
            "`docker compose logs api`."
        )
    detail = _detail_of(response)
    return (
        f"The live run failed (HTTP {status})"
        + (f": {detail}" if detail else ".")
        + " See `docker compose logs api`."
    )


def default_transcript() -> str:
    """The live demo transcript, decoded BOM-free, with a pre-work fallback."""
    for path in (LIVE_SAMPLE_TRANSCRIPT, FALLBACK_TRANSCRIPT):
        try:
            return path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
    return ""


def initial_transcript(session_value: str | None = None) -> str:
    """The transcript to seed the text box with, as ONE string (never a list)."""
    value = session_value or default_transcript()
    return value.lstrip("\ufeff")


def _request(method: str, url: str, payload: dict[str, Any] | None, *, client: Any = None) -> dict[str, Any]:
    """One HTTP call. The timeout is generous on purpose: a live resume runs the
    per-task fan-out plus the analysis agent, which takes minutes, and a request
    timeout aborts a HEALTHY run — the graph keeps going but the tab shows a
    failure. 15 minutes is a ceiling, not an expectation.
    """
    if client is not None:
        if method == "GET":
            response = client.get(url, headers=service_auth_headers())
        elif hasattr(client, "request"):
            response = client.request(method, url, json=payload, headers=service_auth_headers())
        else:
            response = client.post(url, json=payload, headers=service_auth_headers())
        response.raise_for_status()
        return response.json()
    import httpx

    if method == "GET":
        response = httpx.get(url, timeout=LIVE_TIMEOUT_S, headers=service_auth_headers())
    else:
        response = httpx.request(
            method, url, json=payload, timeout=LIVE_TIMEOUT_S, headers=service_auth_headers()
        )
    response.raise_for_status()
    return response.json()


def render_live_graph_tab(
    *,
    base_url: str | None = None,
    client: Any = None,
    poster: Callable[..., dict[str, Any]] | None = None,
    resumer: Callable[..., dict[str, Any]] | None = None,
    loader: Callable[..., dict[str, Any]] | None = None,
    exporter: Callable[..., Path] | None = None,
) -> None:
    """Render the live tab: start a run, recover one, review the pause, resume it.

    A run is held in ``st.session_state["live_run"]`` for convenience, but that is
    deliberately NOT the only way back: a Streamlit restart drops it, so the tab also
    offers an explicit recovery by ``estimation_id`` that reads ``GET …/state``.
    """
    import streamlit as st

    st.caption(
        "Session 13 live — a supervisor flow with two human gates "
        "(POST /v1/estimate/graph/live)."
    )
    transcript = st.text_area(
        "Meeting transcript (≥ 100 characters)",
        value=initial_transcript(st.session_state.get("live_graph_transcript")),
        height=220,
        key="live_graph_transcript",
    )
    estimation_id = st.text_input(
        "estimation_id (optional, ≤ 128 chars)", key="live_graph_estimation_id"
    )

    if st.button("Start live run", type="primary"):
        payload = build_live_payload(transcript, estimation_id or None)
        try:
            with st.spinner("Running the classifier and the structure agent…"):
                body = (poster or _post_start)(payload, base_url=base_url, client=client)
        except Exception as exc:  # noqa: BLE001 — surface the failure, never crash the tab
            st.error(describe_live_error(exc, url=live_url(base_url)))
            return
        st.session_state["live_run"] = body

    # --- recover a run whose session was lost (a restart, a refresh, another tab) --
    body = st.session_state.get("live_run")
    if not body:
        run_id = parse_run_id(estimation_id)
        if run_id and st.button("Open run"):
            try:
                with st.spinner(f"Loading run {run_id}…"):
                    body = (loader or _get_state)(run_id, base_url=base_url, client=client)
            except Exception as exc:  # noqa: BLE001
                st.error(describe_live_error(exc, url=state_url(base_url, run_id)))
                return
            st.session_state["live_run"] = body
    if not body:
        return

    summary = summarise_run(body)
    st.subheader(f"Run {summary['estimation_id']} · {summary['state']}")
    card = pending_review(body)
    subject = review_subject(body)

    # The header must say what is on the table. At gate 1 there is no estimate yet, so
    # "total None over 0 tasks" is true but useless; the structure is the subject.
    if subject and subject["kind"] == "structure":
        st.caption(
            f"status: {summary['status']} · complexity: {summary['complexity']} · "
            f"proposed structure: {subject['modules']} modules, {subject['tasks']} tasks"
        )
    else:
        st.caption(
            f"status: {summary['status']} · complexity: {summary['complexity']} · "
            f"total {summary['total_hours']}h over {summary['tasks']} tasks "
            f"(confidence {summary['confidence']})"
        )

    # --- gate 1: review the proposed module → task tree --------------------- #
    if card and card["gate"] == "structure_review":
        st.markdown("**Proposed structure — review the modules and tasks before approving**")
        rows = structure_rows(body)
        if rows:
            st.table(rows)
        else:
            st.info("The structure agent proposed no modules; approving ends the run empty.")
        for reason in card["reasons"]:
            st.markdown(f"- {reason}")

    # --- the estimate: under review at gate 2, the final report when completed ---- #
    report = final_report(body)
    if report:
        under_review = bool(card and card["gate"] == "final_review")
        st.markdown("**Estimate under review**" if under_review else "**Estimation**")

        head = report_headline(body)
        col_hours, col_tasks, col_grounded, col_conf = st.columns(4)
        col_hours.metric("Total hours", head["total_hours"])
        col_tasks.metric("Tasks", head["tasks"])
        col_grounded.metric(
            "Grounded", f"{head['grounded']}/{head['tasks']}"
            + (f" · {head['ungrounded']} flagged" if head["ungrounded"] else "")
        )
        col_conf.metric("Confidence", head["confidence"])

        # By module, with a subtotal — an estimate is read top-down, not row by row.
        for group in module_groups(body):
            with st.expander(
                f"{group['name']} — {group['hours']} h "
                f"({group['tasks']} tasks, {group['grounded']} grounded)",
                expanded=True,
            ):
                for item in group["items"]:
                    if item["hours"] is None:
                        st.markdown(
                            f"- **{item['task']}** — _no historical analog "
                            "(ungrounded, needs review)_"
                        )
                    else:
                        st.markdown(f"- **{item['task']}** — {item['hours']} h")
                    if item["description"]:
                        st.caption(item["description"])

        if report["reliability"]:
            st.markdown("**Reliability**")
            st.markdown(report["reliability"])
        weak = weak_point_rows(body)
        if weak:
            with st.expander(f"Weak points ({len(weak)})", expanded=False):
                st.table(weak)
        if report["proposal_title"]:
            st.markdown(f"**Proposal:** {report['proposal_title']}")
        if report["errors"]:
            with st.expander(f"{len(report['errors'])} note(s) from validation"):
                for error in report["errors"]:
                    st.markdown(f"- {error}")

        with st.expander("Estimation as Markdown (copy or paste into the client doc)"):
            st.code(estimate_markdown(body), language="markdown")

    if card:
        st.warning(
            f"Awaiting human review — gate `{card['gate']}`. Choose Approve, "
            "Adjust & approve (with edits below), or Reject."
        )
        for reason in card["reasons"]:
            st.markdown(f"- {reason}")
        if card["confidence"] is not None and card["threshold"] is not None:
            st.caption(f"confidence {card['confidence']} vs threshold {card['threshold']}")

        at_structure = card["gate"] == "structure_review"
        overrides_raw = st.text_area(
            (
                'Edited modules (JSON, only for adjust): {"modules": [{"name": ..., '
                '"tasks": [{"name": ...}]}]}'
                if at_structure
                else "estimate_overrides (JSON, only for adjust)"
            ),
            value="",
            height=90,
            key="live_graph_overrides",
        )
        note = st.text_input("Reviewer note (optional)", key="live_graph_note")
        col_approve, col_adjust, col_reject = st.columns(3)
        action = None
        with col_approve:
            if st.button("Approve"):
                action = "approve"
        with col_adjust:
            if st.button("Adjust & approve"):
                action = "adjust"
        with col_reject:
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
                payload = build_resume_payload(
                    action, gate=card["gate"], overrides=overrides, note=note or None
                )
            except ValueError as exc:
                st.error(str(exc))
                return
            try:
                with st.spinner(
                    "Resuming: running the per-task fan-out and the analysis agent. "
                    "This takes a few minutes…"
                ):
                    body = (resumer or _post_resume)(
                        body.get("estimation_id"), payload, base_url=base_url, client=client
                    )
            except Exception as exc:  # noqa: BLE001
                st.error(
                    describe_live_error(
                        exc, url=resume_url(base_url, body.get("estimation_id") or "")
                    )
                )
                return
            st.session_state["live_run"] = body
            st.rerun()

    feed = activity_rows(body)
    if feed:
        st.markdown("**Agent activity**")
        st.table(feed)

    if body.get("state") == "completed":
        st.success(
            f"Run completed — status `{summary['status']}`, "
            f"{summary['total_hours']}h over {summary['tasks']} tasks. "
            "The report above is the deliverable; save the bundle below to keep it."
        )

    # --- save: the state lives in Postgres, but a trace has to be a file ----- #
    if st.button("Save run bundle"):
        try:
            run_dir = (exporter or export_run_bundle)(body)
        except Exception as exc:  # noqa: BLE001 — a write failure must not kill the tab
            st.error(f"Could not save the run bundle: {exc}")
        else:
            st.success(f"Bundle saved to `{run_dir}`")
            st.caption(
                "trace.jsonl · run_state.json · estimate.md · checkpoint.txt · logs.txt"
            )


def _post_start(payload: dict[str, Any], *, base_url: str | None, client: Any = None):
    return _request("POST", live_url(base_url), payload, client=client)


def export_run_bundle(body: dict[str, Any], *, export_root: Path | None = None) -> Path:
    """Write one run's bundle to disk and return its directory.

    The live flow persists its STATE in Postgres, but a checkpoint is not a
    deliverable: it is not readable without the service, and it is not a trace a
    reviewer can open. This writes what outlives the browser session:

    * ``trace.jsonl`` — one line per node event (the graph's own ``events`` trace);
    * ``run_state.json`` — the full ``GraphRunState`` exactly as the API returned it;
    * ``estimate.md`` — the estimation report, the client-facing deliverable;
    * ``checkpoint.txt`` — id, state and pending gate, so a paused run can be resumed;
    * ``logs.txt`` — the node trace, the activity feed and the errors, readable.

    A tab writes files; the API never does (`rules/development.md`). That is why this
    lives here and not in the router.
    """
    from datetime import datetime

    root = Path(export_root) if export_root is not None else EXPORT_ROOT
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    estimation_id = body.get("estimation_id") or "run"
    run_dir = root / f"{stamp}-{estimation_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    events = body.get("events") or []
    (run_dir / "trace.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8"
    )
    (run_dir / "run_state.json").write_text(
        json.dumps(body, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )
    (run_dir / "estimate.md").write_text(estimate_markdown(body), encoding="utf-8")

    gate = (body.get("pending_gate") or {}).get("gate") or "-"
    (run_dir / "checkpoint.txt").write_text(
        f"estimation_id: {estimation_id}\n"
        f"state: {body.get('state')}\n"
        f"status: {body.get('status')}\n"
        f"pending_gate: {gate}\n"
        f"thread_id: s13l:{estimation_id}\n",
        encoding="utf-8",
    )

    head = report_headline(body)
    log_lines = [
        f"estimation_id : {estimation_id}",
        f"state         : {body.get('state')} ({body.get('status')})",
        f"total         : {head['total_hours']}h over {head['tasks']} tasks "
        f"({head['modules']} modules)",
        f"grounded      : {head['grounded']}/{head['tasks']}",
        "",
        "node trace:",
    ]
    log_lines += [f"  {e.get('node')}: {e.get('message')}" for e in events] or ["  (none)"]
    log_lines += ["", "activity:"]
    log_lines += [
        f"  [{e.get('seq')}] {e.get('label')}: {e.get('message')}"
        for e in (body.get("activity") or [])
    ] or ["  (none)"]
    log_lines += ["", "errors:"]
    log_lines += [f"  {e}" for e in (body.get("errors") or [])] or ["  (none)"]
    (run_dir / "logs.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return run_dir


def _get_state(estimation_id: str, *, base_url: str | None, client: Any = None):
    return _request("GET", state_url(base_url, estimation_id), None, client=client)


def _post_resume(
    estimation_id: str | None, payload: dict[str, Any], *, base_url: str | None, client: Any = None
):
    return _request("POST", resume_url(base_url, estimation_id or ""), payload, client=client)
