"""The S14-live graph variants (spec 031, Track 0): off by default, additive when on.

The spec-030 graph must stay byte-for-byte identical unless a flag flips. That is the
whole reason the two variants are keyword-only booleans defaulting to ``False``: the
reference tests, the router and the privilege table all keep working unchanged, and the
live demo opts in.
"""

from __future__ import annotations

from app.domain.graph.supervisor.build import AGENT_NODES, build_supervisor_graph


def _nodes(graph) -> set[str]:
    return {n for n in graph.get_graph().nodes if n not in {"__start__", "__end__"}}


def _edges(graph) -> set[tuple[str, str]]:
    return {(e.source, e.target) for e in graph.get_graph().edges}


# --------------------------------------------------------------------------- #
# Defaults — the spec-030 shape is untouched                                  #
# --------------------------------------------------------------------------- #
def test_the_default_graph_has_no_persistence_agent() -> None:
    assert "persistence_agent" not in _nodes(build_supervisor_graph(None))


def test_the_default_gate_goes_straight_to_end() -> None:
    assert ("human_review_gate", "__end__") in _edges(build_supervisor_graph(None))


def test_the_default_agent_bodies_are_the_spec_030_ones() -> None:
    from app.domain.graph.supervisor.agents import estimate_generator

    assert AGENT_NODES["estimate_generator"] is estimate_generator


# --------------------------------------------------------------------------- #
# competitive=True — same topology, different estimate body                   #
# --------------------------------------------------------------------------- #
def test_competitive_keeps_the_same_node_set() -> None:
    default = _nodes(build_supervisor_graph(None))
    competitive = _nodes(build_supervisor_graph(None, competitive=True))
    assert competitive == default


def test_competitive_keeps_the_same_edges() -> None:
    """Swapping the node BODY must not move a single edge."""
    assert _edges(build_supervisor_graph(None, competitive=True)) == _edges(
        build_supervisor_graph(None)
    )


def test_competitive_does_not_mutate_the_module_level_table() -> None:
    from app.domain.graph.supervisor.agents import estimate_generator

    build_supervisor_graph(None, competitive=True)
    assert AGENT_NODES["estimate_generator"] is estimate_generator


# --------------------------------------------------------------------------- #
# sandboxed=True — one extra terminal leg after the gate                      #
# --------------------------------------------------------------------------- #
def test_sandboxed_adds_exactly_the_persistence_agent() -> None:
    default = _nodes(build_supervisor_graph(None))
    sandboxed = _nodes(build_supervisor_graph(None, sandboxed=True))
    assert sandboxed - default == {"persistence_agent"}


def test_sandboxed_routes_the_gate_through_persistence_then_end() -> None:
    edges = _edges(build_supervisor_graph(None, sandboxed=True))
    assert ("human_review_gate", "persistence_agent") in edges
    assert ("persistence_agent", "__end__") in edges
    assert ("human_review_gate", "__end__") not in edges


def test_sandboxed_leaves_the_star_intact() -> None:
    edges = _edges(build_supervisor_graph(None, sandboxed=True))
    for name in ("requirements_extractor", "budget_searcher", "estimate_generator",
                 "coherence_validator"):
        assert (name, "supervisor") in edges


def test_both_variants_compile_together() -> None:
    graph = build_supervisor_graph(None, competitive=True, sandboxed=True)
    assert "persistence_agent" in _nodes(graph)


# --------------------------------------------------------------------------- #
# Gate trigger 4 — a queued irreversible write forces the pause               #
# --------------------------------------------------------------------------- #
def test_a_queued_persist_request_trips_the_gate_on_its_own(monkeypatch) -> None:
    from app.config import Settings
    from app.domain.graph.supervisor import gate as g

    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    monkeypatch.setattr(g, "get_settings", lambda: settings)

    healthy_but_writing = {
        "estimation_id": "e1",
        "confidence": 0.95,
        "out_of_range": False,
        "components": [{"name": "A"}, {"name": "B"}],
        "grounded_components": 2,
        "persist_requested": True,
    }
    reasons = g.review_reasons(healthy_but_writing)
    assert len(reasons) == 1
    assert "irreversible" in reasons[0]


def test_no_persist_request_keeps_a_healthy_estimate_clean(monkeypatch) -> None:
    from app.config import Settings
    from app.domain.graph.supervisor import gate as g

    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    monkeypatch.setattr(g, "get_settings", lambda: settings)

    healthy = {
        "estimation_id": "e1",
        "confidence": 0.95,
        "out_of_range": False,
        "components": [{"name": "A"}],
        "grounded_components": 1,
    }
    assert g.review_reasons(healthy) == []
