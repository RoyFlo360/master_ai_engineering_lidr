"""The graph build + conditional exit (Session 13, Levels 1 + 3)."""

from __future__ import annotations

from app.domain.graph.build import STATIC_TOPOLOGY, build_graph, route_on_status


def test_route_on_status_table() -> None:
    assert route_on_status({"status": "validated"}) == "validated"
    assert route_on_status({"status": "needs_review"}) == "needs_review"
    assert route_on_status({}) == "validated"


def test_static_topology_lists_the_five_nodes() -> None:
    assert STATIC_TOPOLOGY["nodes"] == [
        "extract_requirements",
        "classify_components",
        "search_budgets",
        "generate_estimate",
        "validate_and_consolidate",
    ]


def test_graph_compiles_without_a_checkpointer() -> None:
    graph = build_graph(None)
    node_names = set(graph.get_graph().nodes)
    for name in STATIC_TOPOLOGY["nodes"]:
        assert name in node_names
