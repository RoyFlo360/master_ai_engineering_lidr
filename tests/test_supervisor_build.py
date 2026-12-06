"""The compiled supervisor graph: a star, and it coexists with the other two graphs."""

from __future__ import annotations

from app.domain.graph.supervisor.build import (
    AGENT_NODES,
    SUPERVISOR_TOPOLOGY,
    build_supervisor_graph,
)


def test_the_graph_compiles_without_a_checkpointer() -> None:
    assert build_supervisor_graph(None) is not None


def test_the_compiled_node_set_equals_the_declared_topology() -> None:
    graph = build_supervisor_graph(None)
    nodes = {n for n in graph.get_graph().nodes if n not in {"__start__", "__end__"}}
    assert nodes == set(SUPERVISOR_TOPOLOGY["nodes"])


def test_the_four_specialists_are_the_briefs_agents() -> None:
    assert set(AGENT_NODES) == {
        "requirements_extractor",
        "budget_searcher",
        "estimate_generator",
        "coherence_validator",
    }


def test_the_gate_is_the_only_exit() -> None:
    graph = build_supervisor_graph(None)
    edges = {(e.source, e.target) for e in graph.get_graph().edges}
    # The gate is the sole predecessor of END.
    assert ("human_review_gate", "__end__") in edges
    assert not any(t == "__end__" and s != "human_review_gate" for s, t in edges)


def test_every_agent_returns_to_the_supervisor() -> None:
    graph = build_supervisor_graph(None)
    edges = {(e.source, e.target) for e in graph.get_graph().edges}
    for name in AGENT_NODES:
        assert (name, "supervisor") in edges, f"{name} must hand control back"


def test_the_other_two_graphs_are_untouched() -> None:
    """The supervisor is a THIRD graph; the pre-work and live topologies must not change."""
    from app.domain.graph.build import build_graph
    from app.domain.graph.build_live import build_live_graph

    prework = {n for n in build_graph(None).get_graph().nodes if n not in {"__start__", "__end__"}}
    live = {n for n in build_live_graph(None).get_graph().nodes if n not in {"__start__", "__end__"}}
    assert "supervisor" not in prework and "supervisor" not in live
    assert "extract_requirements" in prework
    assert "classifier_agent" in live
