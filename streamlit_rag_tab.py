"""Streamlit tab for the grounded estimation chain (Session 11).

This module is the **client** surface of ``POST /v1/estimate/from-transcript``. It
renders what the chain actually returns and nothing it invented:

* the estimate summary, total hours, confidence and the ``grounded`` flag;
* a module → task table with each task's hours (or ``—`` when the schema carries
  ``None``), its evidence badge and its ``rationale`` verbatim;
* the per-line sources behind each task (chunk id, document id, evidence);
* the citation report — counts, plus a status row per line;
* an expander with the retrieved chunks and their distances, so a reader can see
  what the answer had to work with.

Why the module is importable without a Streamlit runtime: importing it must not
execute a single ``st.*`` call — no widgets, no ``set_page_config``. Page-level
side effects belong to ``streamlit_app_loader.py``, which mounts this tab with::

    import streamlit_rag_tab

    tabs = st.tabs(["Typed estimation", "Conversational session", "Grounded RAG"])
    with tabs[2]:
        streamlit_rag_tab.render_rag_tab()

Two decisions are pure functions on purpose, so they are testable without a
browser, an HTTP server or a session:

* :func:`build_request_payload` — exactly the fields the endpoint accepts, only
  when they were supplied. ``rerank=False`` is included: False is a decision, not
  an omission. A blank transcript is rejected *before* a request is paid for.
* :func:`summarise_report` — the citation summary the UI shows, with
  ``ok = dangling_lines == 0 and not dangling_citations``.

Network calls live in :func:`post_estimate`, which takes an injected client (a
``httpx.Client`` today, a stub in a test) and a base URL. Everything else here
takes plain dictionaries, which is also why the rendering helpers can be reused by
a future report page.
"""

from __future__ import annotations

from collections.abc import Callable
from os import getenv
from typing import Any

import streamlit as st

from app.http_auth import service_auth_headers

#: Base URL of the estimator API. Resolved at import because the loader already
#: loads ``.env``; no ``st.*`` call happens here.
API_BASE_URL = getenv("ESTIMATOR_API_BASE_URL", "http://localhost:8000").rstrip("/")

#: The chain's HTTP surface (``app/generation/rag/estimate_router.py``).
ESTIMATE_PATH = "/v1/estimate/from-transcript"

#: Generation is one LLM call plus retrieval; the loader uses the same allowance.
DEFAULT_TIMEOUT = 120.0

#: Session-state key for the tab's chat history.
HISTORY_KEY = "rag_tab_messages"

CONFIG_PATH = "/api/v1/config/retrieval"


def get_runtime_config(*, base_url: str | None = None, client: Any = None) -> dict:
    """Read the effective quality-stage toggles (Session 12)."""
    import httpx

    url = f"{(base_url or API_BASE_URL).rstrip('/')}{CONFIG_PATH}"
    response = (client or httpx).get(
        url, timeout=DEFAULT_TIMEOUT, headers=service_auth_headers()
    )
    response.raise_for_status()
    return response.json()


def put_runtime_config(changes: dict, *, base_url: str | None = None, client: Any = None) -> dict:
    """Persist the given toggle overrides and return the effective config."""
    import httpx

    url = f"{(base_url or API_BASE_URL).rstrip('/')}{CONFIG_PATH}"
    response = (client or httpx).put(
        url, json=changes, timeout=DEFAULT_TIMEOUT, headers=service_auth_headers()
    )
    response.raise_for_status()
    return response.json()

#: Placeholder shown where the schema legitimately has no number.
NO_VALUE = "—"


# --- pure decisions ---------------------------------------------------------


def build_request_payload(
    transcript: str,
    *,
    top_k: int = 5,
    search_mode: str | None = None,
    rerank: bool | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """Build the body of ``POST /v1/estimate/from-transcript``.

    Only fields that were actually supplied are included, because the endpoint
    distinguishes "the client asked for this" from "use the deployment default":
    ``search_mode=None`` and ``rerank=None`` mean "defer to ``Settings``", and
    sending them as ``null`` would be a different statement. ``rerank=False`` is
    therefore kept — it is the explicit "do not rerank", not an omission.

    Args:
        transcript: The client brief. Whitespace-only input raises: the request
            would fail at the API with a 422 after paying for nothing, so it is
            rejected here where the UI can say why.
        top_k: Chunks to retrieve; always sent, the endpoint has a default but the
            UI always shows the effective value.
        search_mode: ``"vector"``/``"hybrid"``, or ``None`` for the default.
        rerank: ``True``/``False``, or ``None`` for the default.
        idempotency_key: Replays the same estimate for the same key.

    Returns:
        The request body.

    Raises:
        ValueError: the transcript is empty or whitespace only.
    """
    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("The transcript is empty; describe the project first.")

    payload: dict[str, Any] = {"transcript": transcript, "top_k": top_k}
    if search_mode is not None:
        payload["search_mode"] = search_mode
    if rerank is not None:
        payload["rerank"] = rerank
    if idempotency_key is not None:
        payload["idempotency_key"] = idempotency_key
    return payload


def summarise_report(report: dict) -> dict:
    """Reduce a ``CitationReport`` payload to the numbers the UI shows.

    ``ok`` is deliberately about *dangling* evidence only: a line marked
    ``insufficient`` is an honest admission that no chunk covered it, which is a
    quality signal, not a broken citation. A dangling id means the estimate cited
    something it was never shown — that is the failure this flag exists for.

    Args:
        report: A ``CitationReport.model_dump()``-shaped mapping.

    Returns:
        Exactly ``{"total_lines", "grounded_lines", "dangling_lines",
        "insufficient_lines", "verified_citations", "dangling_citations", "ok"}``.
    """
    dangling_citations = list(report.get("dangling_citations") or [])
    return {
        "total_lines": report.get("total_lines", 0),
        "grounded_lines": report.get("grounded_lines", 0),
        "dangling_lines": report.get("dangling_lines", 0),
        "insufficient_lines": report.get("insufficient_lines", 0),
        "verified_citations": report.get("verified_citations", 0),
        "dangling_citations": dangling_citations,
        "ok": report.get("dangling_lines", 0) == 0 and not dangling_citations,
    }


def estimate_url(base_url: str | None = None) -> str:
    """Absolute URL of the estimate endpoint for one base URL."""
    return f"{(base_url or API_BASE_URL).rstrip('/')}{ESTIMATE_PATH}"


# --- network (one small function) -------------------------------------------


def post_estimate(
    payload: dict,
    *,
    base_url: str | None = None,
    client: Any = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """POST one payload and return the parsed response body.

    The only place this module reaches the network. ``client`` is injectable (any
    object with ``.post(url, json=..., timeout=...)`` and ``.raise_for_status()``)
    so the tab can be driven by a stub, and the default is a one-shot ``httpx``
    call rather than a long-lived client the tab would have to own.

    Raises:
        httpx.HTTPStatusError: the service answered with an error status.
        httpx.HTTPError: the service could not be reached.
    """
    url = estimate_url(base_url)
    if client is not None:
        response = client.post(url, json=payload, timeout=timeout, headers=service_auth_headers())
    else:
        # Imported here so a caller that injects a client never pays for httpx, and
        # so the module's import surface stays stdlib plus streamlit.
        import httpx

        response = httpx.post(url, json=payload, timeout=timeout, headers=service_auth_headers())
    response.raise_for_status()
    return response.json()


def request_estimate(
    transcript: str,
    *,
    base_url: str | None = None,
    client: Any = None,
    top_k: int = 5,
    search_mode: str | None = None,
    rerank: bool | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """Build the payload and post it in one step (used by the form)."""
    payload = build_request_payload(
        transcript,
        top_k=top_k,
        search_mode=search_mode,
        rerank=rerank,
        idempotency_key=idempotency_key,
    )
    return post_estimate(payload, base_url=base_url, client=client)


# --- payload -> table rows (pure) -------------------------------------------


def estimate_of(body: dict) -> dict:
    """The ``GroundedEstimate`` mapping inside a response body."""
    estimate = body.get("estimate")
    return estimate if isinstance(estimate, dict) else {}


def citation_report_of(body: dict) -> dict | None:
    """The citation report inside a response body, wherever the API puts it.

    Looked up in both obvious places (top level, then beside the estimate) so the
    tab does not break if the chain attaches it later, and ``None`` when the
    response carries no report at all — in which case the section says so instead
    of showing zeros that look like a clean run.
    """
    for candidate in (body.get("citation_report"), estimate_of(body).get("citation_report")):
        if isinstance(candidate, dict) and candidate:
            return candidate
    return None


def module_rows(estimate: dict) -> list[dict]:
    """One row per task, with its module, hours, evidence badge and rationale.

    ``Hours`` is a *string* column: an ungrounded line has no hours and renders
    as an em dash, and mixing that with integers makes Arrow refuse the column
    (``Could not convert '—' with type str: tried to convert to int64``). One
    type per column keeps the table renderable whatever the estimate contains.
    """
    rows: list[dict] = []
    for module in estimate.get("modules") or []:
        for task in module.get("tasks") or []:
            hours = task.get("estimated_hours")
            rows.append(
                {
                    "Module": module.get("name") or NO_VALUE,
                    "Task": task.get("name") or NO_VALUE,
                    "Hours": NO_VALUE if hours is None else str(hours),
                    "Evidence": "grounded" if task.get("grounded") else "insufficient",
                    "Rationale": task.get("rationale") or "",
                }
            )
    return rows


def source_rows(estimate: dict) -> list[dict]:
    """One row per source reference behind a task line.

    Both id columns are strings for the same reason as ``Hours``: a missing id
    must not force Arrow to choose between an object and an int column.
    """
    rows: list[dict] = []
    for module in estimate.get("modules") or []:
        for task in module.get("tasks") or []:
            for source in task.get("sources") or []:
                rows.append(
                    {
                        "Module": module.get("name") or NO_VALUE,
                        "Task": task.get("name") or NO_VALUE,
                        "Chunk": str(source.get("chunk_id", NO_VALUE)),
                        "Document": str(source.get("document_id", NO_VALUE)),
                        "Evidence": source.get("evidence") or "",
                    }
                )
    return rows


def line_rows(report: dict) -> list[dict]:
    """One row per citation-report line: module, task, status and the ids."""
    rows: list[dict] = []
    for line in report.get("lines") or []:
        rows.append(
            {
                "Module": line.get("module") or NO_VALUE,
                "Task": line.get("component") or NO_VALUE,
                "Status": line.get("status") or NO_VALUE,
                "Cited chunks": ", ".join(str(i) for i in line.get("cited_chunk_ids") or [])
                or NO_VALUE,
                "Dangling chunks": ", ".join(
                    str(i) for i in line.get("dangling_chunk_ids") or []
                )
                or NO_VALUE,
            }
        )
    return rows


def chunk_rows(body: dict) -> list[dict]:
    """One row per retrieved chunk, with its provenance and distance.

    Every cell is a string: a sparse row (``distance`` is null for a
    lexical-only hit, gotcha 75) must not force Arrow to pick a column type.
    """
    rows: list[dict] = []
    for chunk in body.get("chunks") or []:
        distance = chunk.get("distance")
        content = chunk.get("content") or ""
        rows.append(
            {
                "Chunk": str(chunk.get("chunk_id", NO_VALUE)),
                "Budget": chunk.get("budget_id") or NO_VALUE,
                "Component": chunk.get("component_id") or NO_VALUE,
                "Source": chunk.get("source") or NO_VALUE,
                "Distance": NO_VALUE if distance is None else f"{float(distance):.3f}",
                "Content": content if len(content) <= 400 else content[:397] + "...",
            }
        )
    return rows


# --- rendering --------------------------------------------------------------


def render_estimate_summary(estimate: dict) -> None:
    """Summary text plus the three numbers a reader checks first."""
    summary = estimate.get("summary") or ""
    if summary:
        st.markdown(summary)

    total_column, confidence_column, grounded_column = st.columns(3)
    total_column.metric("Total hours", estimate.get("total_hours", NO_VALUE))
    confidence_column.metric("Confidence", f"{estimate.get('confidence_pct', NO_VALUE)}%")
    grounded_column.metric(
        "Evidence", "grounded" if estimate.get("grounded") else "no evidence"
    )
    if not estimate.get("grounded"):
        st.warning(
            "This estimate is not evidence-backed: nothing retrieved reached the "
            "model. Do not present it as grounded."
        )


def render_module_table(estimate: dict) -> None:
    """Module → task table: hours, evidence badge and rationale."""
    rows = module_rows(estimate)
    if not rows:
        st.caption("The estimate contains no modules.")
        return
    st.dataframe(rows, hide_index=True, width="stretch")


def render_sources(estimate: dict) -> None:
    """Per-line sources: which chunk and document supports which task, and how."""
    rows = source_rows(estimate)
    if not rows:
        st.caption("No per-line sources: no retrieved chunk supported a task line.")
        return
    st.dataframe(rows, hide_index=True, width="stretch")


def render_citation_report(report: dict | None) -> None:
    """Counts, the ok/not-ok verdict and the per-line status table."""
    if not report:
        st.caption(
            "This response carries no citation report, so grounded/dangling counts "
            "cannot be shown."
        )
        return

    summary = summarise_report(report)
    if summary["ok"]:
        st.success("All citations are traceable to retrieved chunks.")
    else:
        st.error(
            "Dangling citations: "
            f"{', '.join(str(i) for i in summary['dangling_citations']) or 'unknown'}"
        )

    total, grounded, dangling, insufficient = st.columns(4)
    total.metric("Lines", summary["total_lines"])
    grounded.metric("Grounded", summary["grounded_lines"])
    dangling.metric("Dangling", summary["dangling_lines"])
    insufficient.metric("Insufficient", summary["insufficient_lines"])
    st.caption(
        f"{summary['verified_citations']} verified citation occurrence(s); "
        f"{summary['insufficient_lines']} line(s) admitted to having no evidence."
    )

    rows = line_rows(report)
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("The report has no lines: the estimate produced no module tasks.")


def render_chunks(body: dict) -> None:
    """Expander with the retrieved chunks and their distances."""
    rows = chunk_rows(body)
    retrieved = body.get("retrieved", len(rows))
    with st.expander(f"Retrieved chunks ({retrieved})", expanded=False):
        if not rows:
            st.caption("Retrieval returned nothing, so the estimate is ungrounded.")
            return
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption(
            "Distance is cosine distance from the query embedding; a dash means the "
            "chunk came from the lexical branch and has no distance."
        )


def render_result(body: dict) -> None:
    """Render one ``EstimateFromTranscriptResponse`` payload end to end."""
    estimate = estimate_of(body)
    if not estimate:
        st.warning("The response carried no estimate.")
        return

    render_estimate_summary(estimate)

    query = body.get("query") or {}
    if query.get("search_query"):
        st.caption(f"Searched for: {query['search_query']}")

    st.subheader("Modules and tasks")
    render_module_table(estimate)

    st.subheader("Sources per line")
    render_sources(estimate)

    st.subheader("Citation report")
    render_citation_report(citation_report_of(body))

    render_chunks(body)

    with st.expander("Run details", expanded=False):
        st.markdown(
            f"**Retrieved:** {body.get('retrieved', NO_VALUE)}  \n"
            f"**Cached:** {body.get('cached', NO_VALUE)}  \n"
            f"**Validation retries:** {body.get('validation_retries', NO_VALUE)}  \n"
            f"**Pipeline:** {body.get('pipeline_ms', NO_VALUE)} ms"
        )


def numbered_history(history: list[dict]) -> list[tuple[int, dict]]:
    """Display order for the run history: newest first, numbered by run order.

    The number is the run's position in the chronological list, so the newest run
    keeps the highest label ("Estimate 3") while being rendered at the top. Flipping
    the display must not renumber anything: "Estimate 1" always names the first run
    the operator made, otherwise two screenshots of the same session disagree about
    which estimate was which.

    Returns ``[(number, entry), ...]`` newest first; ``[]`` for an empty history.
    """
    return list(enumerate(history, start=1))[::-1]


# --- the tab ---------------------------------------------------------------


def render_rag_tab(
    *,
    base_url: str | None = None,
    client: Any = None,
    poster: Callable[..., dict] | None = None,
    history_key: str = HISTORY_KEY,
) -> None:
    """Render the grounded-estimation tab and keep its chat history.

    Mount with no arguments from ``streamlit_app_loader.py``; pass ``client`` and
    ``base_url`` when the app owns an HTTP client or talks to a non-default host.

    Args:
        base_url: API base URL; defaults to ``ESTIMATOR_API_BASE_URL``.
        client: Optional HTTP client with ``.post(url, json=..., timeout=...)``.
        poster: Optional replacement for :func:`post_estimate`, e.g. an in-process
            caller that skips HTTP entirely.
        history_key: Session-state key holding the conversation.
    """
    send = poster or post_estimate

    st.caption(
        "Grounded estimation: a client transcript in, a module/task estimate out, "
        "with the chunks behind every line. Unsupported lines are marked as such "
        "instead of being presented as evidence."
    )

    # Session 12: the quality-stage toggles, so gate-on vs gate-off is one click
    # (the Redis-backed runtime config; it degrades to Settings when Redis is down).
    with st.expander("Quality stages (runtime toggles)"):
        try:
            config = get_runtime_config(base_url=base_url, client=client)
            cols = st.columns(3)
            new_values = {
                "hallucination_gate_enabled": cols[0].checkbox(
                    "Hallucination gate", value=bool(config.get("hallucination_gate_enabled", True))
                ),
                "augmentation_enabled": cols[1].checkbox(
                    "Augmentation", value=bool(config.get("augmentation_enabled", True))
                ),
                "augmentation_compress": cols[2].checkbox(
                    "Compress sources", value=bool(config.get("augmentation_compress", True))
                ),
            }
            if st.button("Apply toggles", key="rag_apply_toggles"):
                put_runtime_config(new_values, base_url=base_url, client=client)
                st.success("Toggles saved.")
        except Exception as exc:  # noqa: BLE001 - a toggle panel must not break the tab
            st.error(f"Could not read the runtime config: {exc}")

    with st.form("rag_estimate_form", clear_on_submit=False):
        transcript = st.text_area(
            "Client transcript",
            height=220,
            placeholder=(
                "Describe the project as the client did: scope, integrations, "
                "constraints, team, timeline…"
            ),
            help="At least 100 characters: the endpoint rejects shorter briefs.",
        )
        options = st.columns(3)
        top_k = options[0].number_input("Chunks (top_k)", 1, 20, 5, step=1)
        search_mode_label = options[1].selectbox(
            "Search mode", ["auto", "vector", "hybrid"], index=0
        )
        rerank_label = options[2].selectbox("Rerank", ["auto", "on", "off"], index=0)
        submitted = st.form_submit_button("Estimate from transcript", type="primary")

    history: list[dict] = st.session_state.setdefault(history_key, [])

    if submitted:
        search_mode = None if search_mode_label == "auto" else search_mode_label
        rerank = {"auto": None, "on": True, "off": False}[rerank_label]
        try:
            payload = build_request_payload(
                transcript,
                top_k=int(top_k),
                search_mode=search_mode,
                rerank=rerank,
            )
        except ValueError as exc:
            st.error(str(exc))
        else:
            with st.spinner("Running reformulate → retrieve → generate → verify…"):
                try:
                    body = send(payload, base_url=base_url, client=client)
                except Exception as exc:  # noqa: BLE001 - shown to the operator.
                    st.error(f"Estimation failed: {exc}")
                else:
                    history.append({"transcript": transcript, "body": body})

    if not history:
        st.caption("No runs yet. Paste a transcript above to start.")
        return

    for turn, entry in numbered_history(history):
        with st.chat_message("user"):
            st.markdown(entry["transcript"])
        with st.chat_message("assistant"):
            st.markdown(f"**Estimate {turn}**")
            render_result(entry["body"])

    if st.button("Clear history", key=f"{history_key}_clear"):
        st.session_state[history_key] = []
        st.rerun()
