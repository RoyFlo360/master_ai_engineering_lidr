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


class EstimationState(TypedDict, total=False):
    """The state threaded through the graph.

    ``total=False`` so a node may return a partial dict without every key present;
    the initial invoke supplies only ``transcript`` (+ ``estimation_id``).
    """

    transcript: str
    estimation_id: str
    requirements: list[str]
    components: list[Component]
    # Accumulator: grows as each component is searched (reducer = list concat).
    budget_matches: Annotated[list[BudgetMatch], operator.add]
    estimate: Optional[dict]
    status: Optional[str]  # "validated" | "needs_review"
    # Accumulator: soft failures appended by any node, never clobbered.
    errors: Annotated[list[str], operator.add]
    # Accumulator: the per-node trace, one entry per node.
    events: Annotated[list[NodeEvent], operator.add]
