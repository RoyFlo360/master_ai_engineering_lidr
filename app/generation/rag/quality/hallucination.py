"""The semantic hallucination gate (Session 12).

``verify_citations`` proves **referential** integrity: a line cites a chunk that
was retrieved. It cannot prove the number is **entailed** by that chunk — a line
can cite a real source and still invent its hours. The gate adds the semantic
layer in two costs:

1. **Numeric anchor** — the median recorded hours of the line's cited chunks,
   compared with the line's own hours inside a relative tolerance. Free.
2. **Strict judge** — one batched ``LLMWrapper.complete_structured`` call per
   *estimate* (not per line) asking whether each grounded line's number is
   entailed by its evidence. Batched so N grounded lines cost one call.

The judge goes through ``LLMWrapper`` on purpose: this is the generation chain,
not the Session-12 agent, so the "everything goes through the wrapper" rule holds
(and gotcha 14's DeepSeek thinking switch matters if the judge model is DeepSeek).
"""

from __future__ import annotations

import re
import statistics
from typing import Any

import structlog

from app.generation.rag.retrieval.schemas import RetrievedChunk
from app.generation.rag.schemas import (
    GroundedEstimate,
    HallucinationReport,
    JudgeVerdicts,
    LineGate,
)

log = structlog.get_logger(__name__)

#: Matches the structural chunker's frozen template line (``structural.py:37``).
_HOURS_RE = re.compile(r"Estimated hours:\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


def _chunk_hours(chunk: RetrievedChunk) -> float | None:
    """Hours recorded for one chunk: the contract field first, the text second.

    ``estimated_hours`` is authoritative — it is the value the corpus recorded.
    The regex is a fallback for chunks written before the field existed, and it is
    safe only because the chunker's text template is frozen. A chunk with neither
    returns ``None``: "unknown" is not "zero".
    """
    if chunk.estimated_hours is not None:
        return float(chunk.estimated_hours)
    match = _HOURS_RE.search(chunk.content or "")
    if match is None:
        return None
    try:
        return float(match.group(1))
    except ValueError:  # pragma: no cover - the regex guarantees a number
        return None


def _cited_ids(line: Any) -> list[int]:
    return [int(source.chunk_id) for source in getattr(line, "sources", []) or []]


def numeric_anchor(line: Any, chunks_by_id: dict[int, RetrievedChunk]) -> float | None:
    """Median recorded hours over the line's cited chunks that carry a figure.

    The median, not the mean: one outlier analogue must not move the anchor. No
    cited chunk with hours → ``None``, which means "the anchor cannot judge this
    line", not "the line is wrong".
    """
    hours: list[float] = []
    for chunk_id in _cited_ids(line):
        chunk = chunks_by_id.get(chunk_id)
        if chunk is None:
            continue
        value = _chunk_hours(chunk)
        if value is not None:
            hours.append(value)
    if not hours:
        return None
    return float(statistics.median(hours))


def gate_line(
    line: Any,
    chunks_by_id: dict[int, RetrievedChunk],
    *,
    tolerance: float,
    module: str = "",
) -> LineGate:
    """Grade one line on the deterministic anchor alone.

    Order is deliberate: an ungrounded line is ``insufficient`` before any number
    is considered (it has no hours by its own schema rule). A grounded line whose
    hours sit outside the anchor's tolerance is ``degraded``. Anything else is
    ``grounded`` — subject to the judge, which :func:`gate_estimate` folds in.
    """
    component = getattr(line, "name", "")
    if not getattr(line, "grounded", False):
        return LineGate(
            module=module, component=component, status="insufficient",
            reason="line is explicitly unsupported",
        )

    anchor = numeric_anchor(line, chunks_by_id)
    hours = getattr(line, "estimated_hours", None)
    if anchor is not None and hours is not None and anchor > 0:
        deviation = abs(float(hours) - anchor) / anchor
        if deviation > tolerance:
            return LineGate(
                module=module,
                component=component,
                status="degraded",
                numeric_deviation=round(deviation, 4),
                reason=(
                    f"{hours}h is {deviation:.0%} away from the {anchor:g}h anchor "
                    f"implied by its cited chunks."
                ),
            )
        return LineGate(
            module=module,
            component=component,
            status="grounded",
            numeric_deviation=round(deviation, 4),
        )

    return LineGate(module=module, component=component, status="grounded")


def _iter_lines(estimate: GroundedEstimate):
    """Yield ``(module_name, task)`` in module/task order."""
    for module in estimate.modules:
        for task in module.tasks:
            yield module.name, task


async def gate_estimate(
    estimate: GroundedEstimate,
    chunks: list[RetrievedChunk],
    *,
    tolerance: float = 0.5,
    judge_model: str = "gpt-4o-mini",
    use_judge: bool = True,
    wrapper: Any = None,
) -> HallucinationReport:
    """Grade every line of ``estimate`` with the anchor, then the batched judge."""
    chunks_by_id = {chunk.chunk_id: chunk for chunk in chunks}

    graded: list[LineGate] = []
    grounded_indices: list[int] = []
    for module_name, task in _iter_lines(estimate):
        gate = gate_line(task, chunks_by_id, tolerance=tolerance, module=module_name)
        if gate.status == "grounded":
            grounded_indices.append(len(graded))
        graded.append(gate)

    if use_judge and grounded_indices:
        verdicts = await _judge(
            estimate, graded, grounded_indices, judge_model=judge_model, wrapper=wrapper
        )
        # ``None`` means the judge was unavailable; an unavailable judge must not
        # turn every grounded line degraded. Only a returned verdict set may veto.
        if verdicts is not None:
            for position, index in enumerate(grounded_indices):
                verdict = verdicts.get(position)
                if verdict is None or not verdict.entailed:
                    graded[index] = graded[index].model_copy(
                        update={
                            "status": "degraded",
                            "reason": (verdict.reason if verdict else "")
                            or "judge did not confirm the line is entailed by its evidence.",
                        }
                    )

    counts = {"grounded": 0, "degraded": 0, "insufficient": 0}
    for gate in graded:
        counts[gate.status] += 1

    return HallucinationReport(
        total_lines=len(graded),
        grounded_lines=counts["grounded"],
        degraded_lines=counts["degraded"],
        insufficient_lines=counts["insufficient"],
        lines=graded,
    )


async def _judge(
    estimate: GroundedEstimate,
    graded: list[LineGate],
    grounded_indices: list[int],
    *,
    judge_model: str,
    wrapper: Any,
) -> dict[int, Any] | None:
    """One batched judge call: a verdict per grounded line, keyed by position."""
    if wrapper is None:
        from app.dependencies import get_llm_wrapper

        wrapper = get_llm_wrapper()

    lines = [
        {
            "index": position,
            "module": graded[index].module,
            "component": graded[index].component,
        }
        for position, index in enumerate(grounded_indices)
    ]
    user_message = (
        "Decide, for each numbered line, whether the estimate line is supported by "
        "the evidence the model cited. Return one verdict per index.\n\n"
        f"Lines:\n{lines}"
    )
    try:
        result, _meta = wrapper.complete_structured(
            system_prompt=(
                "You are a strict auditor. Answer only whether each line's number is "
                "entailed by its cited evidence; when unsure, say not entailed."
            ),
            user_message=user_message,
            response_model=JudgeVerdicts,
            model=judge_model,
        )
    except Exception as exc:  # noqa: BLE001 - a judge failure must not 500 the chain
        log.warning("hallucination_judge_failed", error=str(exc)[:200])
        return None

    by_index: dict[int, Any] = {}
    for verdict in getattr(result, "verdicts", []) or []:
        by_index[int(verdict.line_index)] = verdict
    return by_index
