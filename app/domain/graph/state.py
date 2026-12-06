"""The graph's shared, typed state (Session 13, Level 1).

A LangGraph ``StateGraph`` threads ONE state object through every node; each node
returns a *partial* update and LangGraph merges it in. For most fields the merge is
last-writer-wins. For a field annotated with a **reducer** the merge is delegated to
that reducer — here ``operator.add``, so a node returns only the *new* items and
LangGraph appends them.

Three accumulator fields use that pattern:

* ``budget_matches`` — ``search_budgets`` searches each component one at a time and
  returns only that component's matches; the reducer grows the list across the loop
  (and, once the live session parallelises the search, across concurrent branches).
* ``errors`` — any node can append a soft failure without clobbering earlier ones.
* ``events`` — every node appends one ``NodeEvent``; this is what the exported trace
  (``artifacts.py``) and the Streamlit tab read, so a run is auditable without a
  paid Logfire token.

Session 13 (live) adds a FOURTH, and it is a different kind: ``task_hours`` uses the
KEYED reducer :func:`merge_task_hours`, not ``operator.add``. The per-task hours run
through a ``Send`` fan-out, and ``interrupt()`` re-executes a node on resume; a plain
concat would append a duplicate row for every task on every pause. Keying on
``(module, task)`` makes a re-emitted row REPLACE the old one.

The live fields below (``complexity`` … ``proposal``) are added beside the pre-work
ones, never instead of them: the pre-work graph still compiles from this state and
its tests pin the three ``operator.add`` accumulators.

``typing_extensions.TypedDict`` (not ``typing.TypedDict``) because Pydantic embeds
these through the response model and older Pythons require the extension import.
"""

from __future__ import annotations

import operator
from typing import Annotated, Optional

from typing_extensions import TypedDict


class Component(TypedDict):
    """One functional component the project decomposes into."""

    name: str
    category: str


class BudgetMatch(TypedDict):
    """A historical reference task retrieved for a component.

    ``amount`` carries the matched historical item's recorded engineer-**hours**
    (the grounding number the estimate is built from); ``distance`` is its cosine
    distance from the query (lower = closer).
    """

    component: str
    reference_budget_id: Optional[str]
    amount: float
    distance: float


class NodeEvent(TypedDict):
    """One node's contribution to the run trace."""

    node: str
    label: str
    message: str


def merge_task_hours(existing: list[dict] | None, new: list[dict] | None) -> list[dict]:
    """Reducer for the per-task hours fan-out accumulator (Session 13 live).

    Keyed by ``(module, task)``, last-write-wins. Unlike ``operator.add`` this is
    IDEMPOTENT: a resume that re-enters a ``Send`` branch — or the recovery join
    rewriting a task's hours — replaces the row instead of appending a second one.

    First-seen order is preserved, because the exported report reads chronologically
    and a fan-out's completion order is not the human's reading order.
    """
    merged: dict[tuple[str | None, str | None], dict] = {
        (row.get("module"), row.get("task")): row for row in (existing or [])
    }
    for row in new or []:
        merged[(row.get("module"), row.get("task"))] = row
    return list(merged.values())


class EstimationState(TypedDict, total=False):
    """The state threaded through the graph.

    ``total=False`` so a node may return a partial dict without every key present;
    the initial invoke supplies only ``transcript`` (+ ``estimation_id``).
    """

    transcript: str
    estimation_id: str

    # --- classifier_agent (Session 13 live) -------------------------------- #
    complexity: Optional[str]  # "low" | "medium" | "high"
    # The cleaned brief every later agent reads; falls back to ``transcript``.
    reformulated_transcript: Optional[str]

    requirements: list[str]
    components: list[Component]
    # Accumulator: grows as each component is searched (reducer = list concat).
    budget_matches: Annotated[list[BudgetMatch], operator.add]

    # --- structure_agent + human gate 1 ------------------------------------ #
    # ``AgentStructure`` dump: modules -> tasks, no hours.
    structure: Optional[dict]
    # ``TaskHoursModuleInput``-shaped, after the human edits/approves the tree.
    approved_modules: Optional[list[dict]]
    gate1_decision: Optional[dict]

    # --- per-task hours (fan-out branch + recovery join) -------------------- #
    # KEYED reducer: idempotent across a resume that re-enters the fan-out.
    task_hours: Annotated[list[dict], merge_task_hours]
    estimate: Optional[dict]

    # --- analysis_agent + human gate 2 ------------------------------------- #
    analysis_report: Optional[dict]  # ReliabilityReport dump
    gate2_decision: Optional[dict]

    # --- proposal_agent (bonus) -------------------------------------------- #
    proposal: Optional[dict]

    status: Optional[str]  # "validated" | "needs_review" | "rejected"
    # Accumulator: soft failures appended by any node, never clobbered.
    errors: Annotated[list[str], operator.add]
    # Accumulator: the per-node trace, one entry per node.
    events: Annotated[list[NodeEvent], operator.add]
