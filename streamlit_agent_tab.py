"""The agentic-estimate tab for the Streamlit client (Session 12).

A thin HTTP client of ``POST /v1/estimate/agent``. It renders what the API returns
and recomputes nothing: a cost, a count or a status shown here is the payload's
value, not a second derivation. The pure helpers at the top are tested without a
Streamlit run; the widget calls live only inside :func:`render_agent_tab`, so the
module imports cleanly.
"""

from __future__ import annotations

import json
from os import getenv
from typing import Any, Callable

import streamlit as st

from app.http_auth import service_auth_headers

API_BASE_URL = getenv("ESTIMATOR_API_BASE_URL", "http://localhost:8000").rstrip("/")
ESTIMATE_PATH = "/v1/estimate/agent"
DEFAULT_TIMEOUT = 180.0
NO_VALUE = "—"


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested)                                                  #
# --------------------------------------------------------------------------- #
def build_request_payload(
    transcript: str, *, max_iterations: int = 10, top_k: int | None = None
) -> dict[str, Any]:
    """The exact request body for ``POST /v1/estimate/agent``."""
    return {
        "transcript": transcript,
        "max_iterations": max_iterations,
        "top_k": top_k,
    }


def summarise_run(result: dict[str, Any]) -> dict[str, Any]:
    """The run-level facts, read verbatim from the payload."""
    usage = result.get("usage") or {}
    return {
        "iterations": result.get("iterations", NO_VALUE),
        "stopped_reason": result.get("stopped_reason", NO_VALUE),
        "tokens_in": usage.get("tokens_in", NO_VALUE),
        "tokens_out": usage.get("tokens_out", NO_VALUE),
        "cost_usd": usage.get("cost_usd", NO_VALUE),
    }


def trace_rows(trace: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per trace step: step, reasoning, action, observation.

    A missing reasoning summary is stated explicitly rather than rendered as a bare
    placeholder: the brief asks for reasoning per step, so "the model emitted none"
    is information, and the reader should not have to guess whether the trace is
    broken or the model was terse.
    """
    rows: list[dict[str, Any]] = []
    for step in trace.get("steps", []) or []:
        rows.append(
            {
                "step": step.get("step"),
                "reasoning": step.get("reasoning_summary")
                or "(no reasoning summary emitted)",
                "action": f"{step.get('tool')}({json.dumps(step.get('tool_args', {}))})",
                "observation": step.get("observation") or NO_VALUE,
            }
        )
    return rows


def component_rows(estimate: dict[str, Any] | None) -> list[dict[str, Any]]:
    """One row per estimated component."""
    if not estimate:
        return []
    return [
        {
            "component": component.get("name"),
            "hours": component.get("estimated_hours", NO_VALUE),
            "rationale": component.get("rationale", ""),
        }
        for component in estimate.get("components", []) or []
    ]


# --------------------------------------------------------------------------- #
# HTTP                                                                        #
# --------------------------------------------------------------------------- #
def estimate_url(base_url: str | None = None) -> str:
    return f"{(base_url or API_BASE_URL).rstrip('/')}{ESTIMATE_PATH}"


def _json_body(response: Any) -> Any:
    """The parsed error body, or ``None`` when the response carried no JSON."""
    try:
        return response.json()
    except Exception:  # noqa: BLE001 - an unparseable body is just "no detail"
        return None


def _describe_validation_error(body: Any) -> str:
    """Turn FastAPI's 422 body into sentences that name the fix.

    The default body is machine-oriented (``"type": "string_too_short"``), and the
    raw exception around it says only "Unprocessable Content" — neither tells a
    user that their transcript was 50 characters and the API needs 100. The bound
    is read from the response's own ``ctx.min_length`` so the client never holds a
    second copy of the rule.
    """
    detail = body.get("detail") if isinstance(body, dict) else None

    # A route-raised HTTPException (e.g. a model outside the allow-list) puts a
    # plain string here; only body validation produces the list form.
    if isinstance(detail, str):
        return f"The request was rejected: {detail}"
    if not isinstance(detail, list) or not detail:
        return "The request was rejected as invalid (HTTP 422)."

    messages: list[str] = []
    for item in detail:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        loc = item.get("loc") or []
        field = str(loc[-1]) if loc else "request"

        if kind in ("string_too_short", "string_too_long"):
            raw = item.get("input")
            length = len(raw) if isinstance(raw, str) else None
            bound = (item.get("ctx") or {}).get(
                "min_length" if kind == "string_too_short" else "max_length"
            )
            sentence = f"The {field} is too {'short' if kind == 'string_too_short' else 'long'}"
            if length is not None:
                sentence += f": {length} characters"
            if isinstance(bound, int):
                sentence += f", and the API accepts at least {bound}" if kind == "string_too_short" \
                    else f", and the API accepts at most {bound}"
            sentence += "."
            if field == "transcript":
                sentence += (
                    " Paste the full meeting transcript — a one-line summary is not "
                    "enough for the agent to decompose into components."
                )
            messages.append(sentence)
        elif kind == "missing":
            messages.append(f"The request is missing {field}.")
        else:
            messages.append(f"{field}: {item.get('msg', 'invalid value')}.")

    return " ".join(messages) or "The request was rejected as invalid (HTTP 422)."


def describe_api_error(exc: BaseException, *, url: str | None = None) -> str:
    """One actionable message for a failed agent request.

    The tab is the only place a user sees the API's answer, so a raw ``httpx``
    repr ("Client error '422 Unprocessable Content' for url ...") is a bug: it
    states neither the cause nor the next step. Every branch below names both; the
    status stays visible in the caption and in ``docker compose logs api``.
    """
    response = getattr(exc, "response", None)
    if response is None:
        target = url or estimate_url()
        return (
            f"Cannot reach the estimator API at {target}. "
            "Check that the stack is running (`docker compose ps`) and try again."
        )

    status = getattr(response, "status_code", None)
    body = _json_body(response)

    if status == 422:
        return _describe_validation_error(body)
    if status == 503:
        return (
            "The API is running but has no OpenAI API key, so the agent cannot call "
            "the Responses API. Set OPENAI_API_KEY in .env and restart the API."
        )
    if status == 502:
        return (
            "The agent run failed upstream (the model provider returned an error). No "
            "estimate was produced. Retry in a moment; if it persists, check "
            "`docker compose logs api`."
        )
    if status == 500:
        return (
            "The API failed while running the agent, so no estimate was produced. "
            "Check `docker compose logs api` for the traceback."
        )

    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, str) and detail:
        return f"The API answered {status}: {detail}"
    return f"The API answered {status}. Check `docker compose logs api` for details."


def post_estimate(
    payload: dict[str, Any], *, base_url: str | None = None, client: Any = None
) -> dict[str, Any]:
    """POST one request, raising on a non-2xx with the status and body attached."""
    import httpx

    url = estimate_url(base_url)
    http = client or httpx
    response = http.post(
        url, json=payload, timeout=DEFAULT_TIMEOUT, headers=service_auth_headers()
    )
    response.raise_for_status()
    return response.json()


# --------------------------------------------------------------------------- #
# Render                                                                      #
# --------------------------------------------------------------------------- #
def render_error(exc: BaseException, *, url: str | None = None) -> None:
    """Show a failed request in words a user can act on.

    The status is kept in a caption rather than the main line: it is useful to a
    developer debugging the stack, and noise to the person who just pasted a
    transcript that was too short.
    """
    st.error(describe_api_error(exc, url=url))
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is not None:
        st.caption(f"HTTP {status} from the estimator API.")


def render_cost_line(result: dict[str, Any]) -> None:
    summary = summarise_run(result)
    st.caption(
        f"iterations={summary['iterations']} · stopped={summary['stopped_reason']} · "
        f"tokens in/out={summary['tokens_in']}/{summary['tokens_out']} · "
        f"cost=${summary['cost_usd']}"
    )


def render_result(result: dict[str, Any]) -> None:
    estimate = result.get("estimate")
    if estimate is None:
        # A refusal is a first-class outcome, not a crash: say why in the API's own
        # words and what the sender can do about it (``message`` carries both).
        explanation = result.get("message")
        if explanation:
            st.error(explanation)
        else:
            st.warning("The agent stopped without producing a structured estimate.")
    else:
        st.subheader("Estimate")
        st.table(component_rows(estimate))
        st.write(f"**Total: {estimate.get('total_hours', NO_VALUE)} h** "
                 f"· confidence: {estimate.get('confidence', NO_VALUE)}")
        if estimate.get("assumptions"):
            st.caption("Assumptions: " + "; ".join(estimate["assumptions"]))

    st.subheader("Trace")
    rows = trace_rows(result.get("trace", {}))
    if not rows:
        if result.get("stopped_reason") == "out_of_scope":
            st.info(
                "(refused before any tool ran — no budget search was made, so there "
                "is no trace to show)"
            )
        else:
            st.info("(no tool steps — the agent answered without calling any tool)")
    for row in rows:
        st.markdown(
            f"**STEP {row['step']}**  \n"
            f"reasoning: {row['reasoning']}  \n"
            f"action: `{row['action']}`  \n"
            f"observation: {row['observation']}"
        )
    render_cost_line(result)


def render_agent_tab(
    *,
    base_url: str | None = None,
    client: Any = None,
    poster: Callable[..., dict] | None = None,
    history_key: str = "agent_tab_messages",
) -> None:
    """Render the agentic-estimate tab."""
    send = poster or post_estimate

    st.caption(
        "Agentic estimation: a transcript goes to the manual reason→act→observe loop, "
        "which searches budgets per component and returns an estimate plus its trace."
    )

    with st.form("agent_estimate_form", clear_on_submit=False):
        transcript = st.text_area("Client transcript", height=220, key="agent_transcript")
        col_a, col_b = st.columns(2)
        max_iterations = col_a.number_input("Max iterations", 1, 50, 10)
        top_k = col_b.number_input("Top-k per search", 1, 50, 5)
        submitted = st.form_submit_button("Run agent")

    if submitted and transcript.strip():
        payload = build_request_payload(
            transcript, max_iterations=int(max_iterations), top_k=int(top_k)
        )
        try:
            result = send(payload, base_url=base_url, client=client)
        except Exception as exc:  # noqa: BLE001 - surface the failure, do not crash the page
            render_error(exc, url=estimate_url(base_url))
            return
        st.session_state[history_key] = [{"transcript": transcript, "result": result}]

    for turn in st.session_state.get(history_key, []):
        with st.chat_message("user"):
            st.write(turn["transcript"][:400])
        with st.chat_message("assistant"):
            render_result(turn["result"])

    if st.button("Clear history", key="agent_clear"):
        st.session_state[history_key] = []
