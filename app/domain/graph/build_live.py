"""Wire the LIVE multi-agent estimation graph (Session 13 live / Track L).

The pre-work graph (``build_graph``) stays exactly as it was: five component-level
nodes, static edges, a conditional exit. ``POST /graph`` and the fifth Streamlit tab
depend on that compiled shape, so this module never rewires it.

``build_live_graph`` is a SECOND compiled graph over the same ``EstimationState``::

    START → classifier_agent
    classifier_agent      ──Command(goto)──▶ structure_agent      (HANDOVER 1)
    structure_agent       ──edge──▶          human_gate_structure (interrupt #1)
    human_gate_structure  ──Send fan-out──▶  estimate_task_hours × N  (parallel)
    estimate_task_hours   ──edge──▶          recover_and_handover (join)
    recover_and_handover  ──Command(goto)──▶ analysis_agent       (HANDOVER 2)
    analysis_agent        ──edge──▶          human_gate_analysis  (interrupt #2)
    human_gate_analysis   ──conditional──▶   proposal_agent | END

Two nodes route with ``Command(goto=…, update=…)``; two call ``interrupt()``. The
fan-out uses the ``Send`` API with the keyed ``merge_task_hours`` reducer. A
checkpointer is REQUIRED for anything to resume — but ``None`` still compiles, for the
offline smoke run.
"""

from __future__ import annotations

import structlog
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.domain.graph.agents.analysis import analysis_agent
from app.domain.graph.agents.classifier import classifier_agent
from app.domain.graph.agents.gates import human_gate_analysis, human_gate_structure
from app.domain.graph.agents.hours import estimate_task_hours, recover_and_handover
from app.domain.graph.agents.proposal import proposal_agent
from app.domain.graph.agents.structure import structure_agent
from app.domain.graph.state import EstimationState

log = structlog.get_logger()

#: The declared topology, pinned so the drawing and the compiled graph cannot drift.
LIVE_TOPOLOGY: dict[str, list[str] | list[tuple[str, str]]] = {
    "nodes": [
        "classifier_agent",
        "structure_agent",
        "human_gate_structure",
        "estimate_task_hours",
        "recover_and_handover",
        "analysis_agent",
        "human_gate_analysis",
        "proposal_agent",
    ],
    "edges": [
        ("START", "classifier_agent"),
        # classifier → structure and recover → analysis are Command(goto) handovers.
        ("structure_agent", "human_gate_structure"),
        ("human_gate_structure", "estimate_task_hours"),
        ("human_gate_structure", "recover_and_handover"),
        ("estimate_task_hours", "recover_and_handover"),
        ("analysis_agent", "human_gate_analysis"),
        ("human_gate_analysis", "proposal_agent"),
        ("human_gate_analysis", "END"),
        ("proposal_agent", "END"),
    ],
}


def fan_out_hours(state: EstimationState):
    """Conditional edge after gate 1: one ``Send`` per approved task.

    Each ``Send`` carries a single task as the branch's input state, so
    ``estimate_task_hours`` runs once per task IN PARALLEL. With no approved tasks it
    routes straight to the join, so the graph never stalls.
    """
    modules = state.get("approved_modules") or []
    sends = [
        Send(
            "estimate_task_hours",
            {"module": m.get("name"), "task": t.get("name"), "description": t.get("description")},
        )
        for m in modules
        for t in (m.get("tasks") or [])
        if t.get("name")
    ]
    return sends or "recover_and_handover"


def route_after_gate2(state: EstimationState) -> str:
    """Conditional edge after gate 2: draft the bonus proposal, or end.

    ``get_settings`` is imported HERE, not at module scope: every node in this package
    resolves its dependencies lazily so a test can monkeypatch the seam (the same
    discipline ``nodes.py`` follows).
    """
    from app.config import get_settings

    settings = get_settings()
    decision = state.get("gate2_decision") or {}
    if settings.GRAPH_PROPOSAL_ENABLED and decision.get("want_proposal"):
        return "proposal"
    return "end"


def build_live_graph(checkpointer=None):
    """Build and compile the live multi-agent estimation graph.

    ``checkpointer`` persists state per ``thread_id`` (``AsyncPostgresSaver`` in the
    app, ``MemorySaver`` in tests). It is REQUIRED for the interrupts to resume; a
    ``None`` checkpointer still compiles, for the offline smoke run.
    """
    builder = StateGraph(EstimationState)

    builder.add_node("classifier_agent", classifier_agent)
    builder.add_node("structure_agent", structure_agent)
    builder.add_node("human_gate_structure", human_gate_structure)
    builder.add_node("estimate_task_hours", estimate_task_hours)
    builder.add_node("recover_and_handover", recover_and_handover)
    builder.add_node("analysis_agent", analysis_agent)
    builder.add_node("human_gate_analysis", human_gate_analysis)
    builder.add_node("proposal_agent", proposal_agent)

    builder.add_edge(START, "classifier_agent")
    # classifier_agent → structure_agent is a Command(goto) HANDOVER (no static edge).
    builder.add_edge("structure_agent", "human_gate_structure")
    builder.add_conditional_edges(
        "human_gate_structure",
        fan_out_hours,
        ["estimate_task_hours", "recover_and_handover"],
    )
    # Every fan-out branch joins at recover_and_handover (runs once per super-step).
    builder.add_edge("estimate_task_hours", "recover_and_handover")
    # recover_and_handover → analysis_agent is a Command(goto) HANDOVER.
    builder.add_edge("analysis_agent", "human_gate_analysis")
    builder.add_conditional_edges(
        "human_gate_analysis",
        route_after_gate2,
        {"proposal": "proposal_agent", "end": END},
    )
    builder.add_edge("proposal_agent", END)

    return builder.compile(checkpointer=checkpointer)
