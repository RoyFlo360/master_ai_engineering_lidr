"""Session 13 — the estimation flow as an explicit LangGraph ``StateGraph``.

Where Session 12 drove the flow with a hand-written reason→act→observe loop, this
package re-expresses it as a graph: five typed nodes wired sequentially, a shared
``TypedDict`` state with accumulator reducers, a Postgres checkpointer for
persistence, and Logfire spans for observability.

Architecturally the graph is CONDUCTOR territory (it composes ``generation/rag``
retrieval + structured generation), so it lives under ``app/domain/`` beside
``agent_estimation.py``. Nodes self-wire their dependencies through local
``from app.dependencies import ...`` imports, so each node stays a pure
``state -> partial update`` function.

The external contract is unchanged: transcript in, structured estimate + ``status``
out.
"""

from __future__ import annotations

from app.domain.graph.build import build_graph
from app.domain.graph.state import BudgetMatch, Component, EstimationState

__all__ = ["build_graph", "BudgetMatch", "Component", "EstimationState"]
