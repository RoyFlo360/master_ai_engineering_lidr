"""Contradiction synthesis for per-task hours (Session 13).

When the historical neighbours of a task disagree — their recorded hours are
widely spread — reporting a single number is a false precision. This module turns
that spread into an honest ``HourRange`` (low / high / point + a reason), and stays
out of the way when the neighbours agree.

It is a pure function over hours: no retrieval, no LLM, no settings read. That is
what lets ``task_hours`` consume it conditionally (``SYNTHESIS_ENABLED``) without
paying for it, and what lets the test pin every boundary exactly.

The threshold is the **coefficient of variation** (population stdev / mean), not an
absolute spread: 20 ± 6 hours and 200 ± 60 hours are equally uncertain, and an
absolute threshold would call the second one contradictory and the first one clean.
"""

from __future__ import annotations

import statistics

from app.generation.rag.schemas import HourRange

#: Default boundary on the coefficient of variation. Above it, the neighbours are
#: treated as contradicting and a range is reported instead of a point.
CONTRADICTION_THRESHOLD = 0.35


def synthesize_range(
    hours: list[int], *, contradiction_threshold: float = CONTRADICTION_THRESHOLD
) -> HourRange | None:
    """Return an ``HourRange`` when ``hours`` contradict, else ``None``.

    ``None`` means "the neighbours agree (or there is nothing to compare)": the
    caller keeps its point estimate. A single value has no dispersion and never
    contradicts; two identical values likewise.
    """
    values = [h for h in hours]
    if len(values) < 2:
        return None

    mean = statistics.fmean(values)
    if mean <= 0:
        return None
    dispersion = statistics.pstdev(values) / mean
    if dispersion <= contradiction_threshold:
        return None

    return HourRange(
        low=min(values),
        high=max(values),
        point=round(mean),
        reason=(
            f"historical analogues disagree: coefficient of variation "
            f"{dispersion:.2f} > {contradiction_threshold:.2f}"
        ),
    )
