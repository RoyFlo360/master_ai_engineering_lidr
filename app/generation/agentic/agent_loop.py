"""The hand-written agent loop (Session 12).

A senior developer reads this and recognises everything: a loop that calls an LLM
which *decides*, runs *tools*, and stops when it is done. No framework.

DELIBERATE EXCEPTION to this repo's convention: every other LLM call goes through
``LLMWrapper``. This module talks to the raw OpenAI Responses API on purpose —
driving the reason→act→observe loop by hand is the whole exercise, so the steps
are visible and captured in a trace. Do not "fix" this to import ``LLMWrapper``;
a maintainability test pins the absence.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from app.generation.agentic.agent_schemas import (
    AgentEstimate,
    AgentRunResult,
    AgentStep,
    AgentTrace,
    AgentUsage,
)
from app.generation.agentic.agent_tools import (
    TOOL_SCHEMAS,
    RetrievalBackend,
    default_retrieval_backend,
    dispatch_tool,
)

log = structlog.get_logger(__name__)


def _function_calls(output: list[Any]) -> list[Any]:
    return [item for item in output if getattr(item, "type", None) == "function_call"]


def _reasoning_summary(output: list[Any]) -> str | None:
    """Concatenate the reasoning-summary text emitted in one turn, if any."""
    parts: list[str] = []
    for item in output:
        if getattr(item, "type", None) != "reasoning":
            continue
        for summary in getattr(item, "summary", None) or []:
            text = getattr(summary, "text", None)
            if text:
                parts.append(text)
    return " ".join(parts) if parts else None


def _usage_of(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0
    return int(getattr(usage, "input_tokens", 0) or 0), int(
        getattr(usage, "output_tokens", 0) or 0
    )


def _out_of_scope_message(search_calls: int) -> str:
    """Why no estimate was produced, and what the sender can do about it.

    Two distinct facts reach the user as two distinct sentences, because they call
    for different actions: a transcript the agent never decomposed (almost always
    not software work) versus software work the corpus cannot price (a coverage
    gap, fixed by ingesting more budgets).
    """
    if search_calls == 0:
        return (
            "This transcript was not treated as a software project, so the agent ran no "
            "budget search and produced no estimate. This estimator only covers software "
            "work — backends, APIs, web and mobile apps, integrations and data. Check "
            "that the transcript describes software scope and submit it again."
        )
    return (
        "The agent searched the historical budgets for every component it identified but "
        "found nothing comparable, so it produced no estimate instead of inventing "
        "numbers. Either the transcript falls outside the software scope this estimator "
        "covers, or the corpus has no analogous budgets yet. Check the topics in the "
        "transcript, or ingest more budgets, and submit it again."
    )


async def run_estimation_agent(
    transcript: str,
    *,
    client: Any,
    model: str,
    system_prompt: str,
    final_instruction: str,
    reasoning_effort: str = "medium",
    max_iterations: int = 10,
    retrieval_backend: RetrievalBackend | None = None,
) -> AgentRunResult:
    """Run the manual agent loop over a transcript and return estimate + trace.

    ``client`` is an ``AsyncOpenAI`` instance. ``retrieval_backend`` overrides how
    ``search_budgets`` finds budgets, so the loop can be tested (and debugged) with
    no database.
    """
    backend = retrieval_backend or default_retrieval_backend
    trace = AgentTrace()
    step_no = 0
    stopped_reason = "completed"
    # Evidence accounting: how many budget searches actually ran, and how many
    # historical items they returned. An estimate is only honest when it rests on
    # retrieved software budgets — see the out-of-scope gate after the loop.
    search_calls = 0
    evidence_items = 0

    log.info("agent_run_start", model=model, effort=reasoning_effort)
    response = await client.responses.create(
        model=model,
        instructions=system_prompt,
        input=[{"role": "user", "content": transcript}],
        tools=TOOL_SCHEMAS,
        reasoning={"effort": reasoning_effort, "summary": "auto"},
        store=True,
    )
    iterations = 1
    tokens_in, tokens_out = _usage_of(response)

    while True:
        calls = _function_calls(getattr(response, "output", []) or [])
        if not calls:
            break
        if iterations >= max_iterations:
            stopped_reason = "max_iterations"
            log.warning("agent_max_iterations_reached", iterations=iterations)
            break

        # The model reasons once per turn even with several parallel tool calls,
        # so the summary belongs to the turn: attach it to the first step and mark
        # siblings as parallel calls of that same turn.
        reasoning = _reasoning_summary(response.output)
        first_step = step_no + 1
        tool_outputs: list[dict[str, Any]] = []
        for call in calls:
            step_no += 1
            step_reasoning = (
                reasoning
                if step_no == first_step
                else f"(parallel tool call in the same turn as STEP {first_step})"
            )
            name = getattr(call, "name", "unknown")
            if name == "search_budgets":
                # Counted as an attempt even when it fails: the refusal message
                # distinguishes "never searched" from "searched and found nothing".
                search_calls += 1
            try:
                raw_args = json.loads(call.arguments)
            except (json.JSONDecodeError, TypeError) as exc:
                raw_args = {}
                result: dict[str, Any] = {"error": f"arguments were not valid JSON: {exc}"}
            else:
                try:
                    result = await dispatch_tool(name, raw_args, backend=backend)
                except Exception as exc:  # noqa: BLE001 - return the error so the model self-corrects
                    log.warning("agent_tool_error", tool=name, error=str(exc)[:200])
                    result = {"error": f"{type(exc).__name__}: {exc}"}

            if name == "search_budgets" and isinstance(result, dict) and "count" in result:
                if result["count"] > 0:
                    evidence_items += int(result["count"])

            observation = (
                result.get("summary") or result.get("error") or json.dumps(result)[:200]
            )
            trace.steps.append(
                AgentStep(
                    step=step_no,
                    reasoning_summary=step_reasoning,
                    tool=name,
                    tool_args=raw_args,
                    observation=observation,
                )
            )
            tool_outputs.append(
                {
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": json.dumps(result),
                }
            )

        response = await client.responses.create(
            model=model,
            previous_response_id=response.id,
            input=tool_outputs,
            tools=TOOL_SCHEMAS,
            reasoning={"effort": reasoning_effort, "summary": "auto"},
            store=True,
        )
        iterations += 1
        turn_in, turn_out = _usage_of(response)
        tokens_in += turn_in
        tokens_out += turn_out

    estimate: AgentEstimate | None = None
    message: str | None = None
    if stopped_reason == "completed" and evidence_items == 0:
        # No retrieved software budget backs anything the model could return, so a
        # final parse would only launder an invention into a structured answer.
        # Refuse instead: for an out-of-domain transcript (a house, a factory line)
        # the model simply answers and calls no tool, and the old code turned that
        # into a confident table of hours.
        stopped_reason = "out_of_scope"
        message = _out_of_scope_message(search_calls)
        log.warning("agent_out_of_scope", search_calls=search_calls)
    elif stopped_reason != "max_iterations":
        try:
            parsed = await client.responses.parse(
                model=model,
                previous_response_id=response.id,
                input=[{"role": "user", "content": final_instruction}],
                text_format=AgentEstimate,
                store=True,
            )
            estimate = parsed.output_parsed
            iterations += 1
        except Exception as exc:  # noqa: BLE001 - a failed final parse is a stop reason, not a crash
            log.error("agent_final_parse_failed", error=str(exc)[:300])
            stopped_reason = "no_final_estimate"

    if estimate is None and stopped_reason == "completed":
        stopped_reason = "no_final_estimate"

    log.info(
        "agent_run_done",
        iterations=iterations,
        steps=len(trace.steps),
        stopped_reason=stopped_reason,
    )
    # Tokens are real; the cost is priced by the caller (the router has the model
    # table). Reporting zero here would be a lie dressed as a number.
    usage = AgentUsage(tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=0.0)
    return AgentRunResult(
        estimate=estimate,
        trace=trace,
        iterations=iterations,
        stopped_reason=stopped_reason,  # type: ignore[arg-type]
        usage=usage,
        message=message,
    )


# --------------------------------------------------------------------------- #
# Session 13 — the two-phase agent (structure proposal + hours recovery).     #
# --------------------------------------------------------------------------- #
def _reasoning_kwargs(model: str, effort: str) -> dict[str, Any] | None:
    """Reasoning kwargs for gpt-5-family models; ``None`` for plain chat models."""
    if model.lower().startswith("gpt-5"):
        return {"effort": effort, "summary": "auto"}
    return None


async def run_structure_agent(
    brief: str,
    *,
    client: Any,
    model: str,
    reasoning_effort: str = "medium",
    persona: str | None = None,
) -> tuple[Any, AgentTrace]:
    """Phase 1 — propose a module -> task structure from a project brief.

    A single structured call: the structure needs no retrieval, so there are no
    tools and the trace is empty. Returns ``(AgentStructure, AgentTrace())``.
    """
    from app.prompts.loader import render_agent_structure_prompt

    system, final = render_agent_structure_prompt()
    inputs: list[dict[str, Any]] = [{"role": "user", "content": brief}]
    if persona:
        inputs.append({"role": "user", "content": persona})
    inputs.append({"role": "user", "content": final})
    kwargs: dict[str, Any] = {
        "model": model,
        "instructions": system,
        "input": inputs,
        "text_format": _agent_structure_type(),
        "store": True,
    }
    reasoning = _reasoning_kwargs(model, reasoning_effort)
    if reasoning is not None:
        kwargs["reasoning"] = reasoning
    response = await client.responses.parse(**kwargs)
    structure = response.output_parsed
    log.info("agent_structure_done", model=model, modules=len(getattr(structure, "modules", [])))
    return structure, AgentTrace()


def _agent_structure_type():
    from app.generation.agentic.agent_schemas import AgentStructure

    return AgentStructure


async def run_task_hours_recovery_agent(
    flagged: list[Any],
    *,
    client: Any,
    model: str,
    reasoning_effort: str = "medium",
    max_iterations: int = 10,
    retrieval_backend: RetrievalBackend | None = None,
    consensus_fn: Any,
    persona: str | None = None,
) -> Any:
    """Phase 2 — recover hours for flagged tasks with search + derive tools.

    The agent decides what to search; the injected ``consensus_fn`` does the
    arithmetic. Derivations are collected from the ``derive_task_hours`` tool
    results, so no terminal parse is needed.
    """
    import json

    from app.generation.agentic.agent_schemas import AgentTaskDerivation, AgentTaskHoursRun
    from app.generation.agentic.agent_tools import TOOL_SCHEMAS_RECOVERY, dispatch_recovery_tool
    from app.prompts.loader import render_agent_hours_recovery_prompt

    backend = retrieval_backend or default_retrieval_backend
    system, final = render_agent_hours_recovery_prompt()
    payload = [
        {"module": t.module, "task": t.task, "description": t.description, "reason": t.reason}
        for t in flagged
    ]
    opening = (
        "These tasks could not be grounded deterministically. Search for analogues "
        "and derive hours for each:\n" + json.dumps(payload, ensure_ascii=False)
    )
    if persona:
        opening += "\n\nOperator instructions: " + persona
    opening += "\n\n" + final

    kwargs: dict[str, Any] = {
        "model": model,
        "instructions": system,
        "input": [{"role": "user", "content": opening}],
        "tools": TOOL_SCHEMAS_RECOVERY,
        "store": True,
    }
    reasoning = _reasoning_kwargs(model, reasoning_effort)
    if reasoning is not None:
        kwargs["reasoning"] = reasoning
    response = await client.responses.create(**kwargs)

    trace = AgentTrace()
    derivations: list[AgentTaskDerivation] = []
    iterations = 1
    stopped_reason = "completed"
    step_no = 0

    while True:
        calls = _function_calls(getattr(response, "output", []) or [])
        if not calls:
            break
        if iterations >= max_iterations:
            stopped_reason = "max_iterations"
            break
        reasoning_summary = _reasoning_summary(response.output)
        first_step = step_no + 1
        tool_outputs: list[dict[str, Any]] = []
        for call in calls:
            step_no += 1
            step_reasoning = (
                reasoning_summary
                if step_no == first_step
                else f"(parallel tool call in the same turn as STEP {first_step})"
            )
            name = getattr(call, "name", "unknown")
            try:
                raw_args = json.loads(call.arguments)
            except (json.JSONDecodeError, TypeError) as exc:
                raw_args = {}
                result: dict[str, Any] = {"error": f"arguments were not valid JSON: {exc}"}
            else:
                try:
                    result = await dispatch_recovery_tool(
                        name, raw_args, backend=backend, consensus_fn=consensus_fn
                    )
                except Exception as exc:  # noqa: BLE001 - surface to the model, do not crash
                    log.warning("agent_recovery_tool_error", tool=name, error=str(exc)[:200])
                    result = {"error": f"{type(exc).__name__}: {exc}"}
            if name == "derive_task_hours" and result.get("module") is not None:
                derivations.append(
                    AgentTaskDerivation(
                        module=result["module"],
                        task=result["task"],
                        has_match=bool(result.get("has_match")),
                        estimated_hours=result.get("estimated_hours"),
                        reliability=result.get("reliability"),
                    )
                )
            observation = result.get("summary") or result.get("error") or json.dumps(result)[:200]
            trace.steps.append(
                AgentStep(
                    step=step_no,
                    reasoning_summary=step_reasoning,
                    tool=name,
                    tool_args=raw_args,
                    observation=observation,
                )
            )
            tool_outputs.append(
                {"type": "function_call_output", "call_id": call.call_id, "output": json.dumps(result)}
            )
        chained: dict[str, Any] = {
            "model": model,
            "previous_response_id": response.id,
            "input": tool_outputs,
            "tools": TOOL_SCHEMAS_RECOVERY,
            "store": True,
        }
        if reasoning is not None:
            chained["reasoning"] = reasoning
        response = await client.responses.create(**chained)
        iterations += 1

    return AgentTaskHoursRun(
        derivations=derivations,
        trace=trace,
        iterations=iterations,
        stopped_reason=stopped_reason,
    )
