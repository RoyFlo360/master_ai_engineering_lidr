"""The live graph's topology: the ``Send`` fan-out, the exit router, the wiring.

Track L ships BESIDE the pre-work graph, not on top of it: ``POST /graph`` and the
fifth tab must keep working, so ``build_graph`` stays byte-compatible and
``build_live_graph`` is the new compiled graph. Both compile from the same
``EstimationState``.
"""

from __future__ import annotations

from langgraph.types import Send

from app.config import Settings
from app.domain.graph.build import build_graph
from app.domain.graph.build_live import build_live_graph


def _settings(monkeypatch, **kwargs):
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", **kwargs)
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    return settings


def _sent_nodes(sends) -> list[str]:
    return [s.node for s in sends]


def test_fan_out_emits_one_send_per_task(monkeypatch) -> None:
    from app.domain.graph.build_live import fan_out_hours

    _settings(monkeypatch)
    state = {
        "approved_modules": [
            {"name": "Auth", "tasks": [{"name": "Login", "description": "d"}, {"name": "Reset"}]},
            {"name": "Search", "tasks": [{"name": "Index", "description": "build"}]},
        ]
    }
    sends = fan_out_hours(state)

    assert all(isinstance(s, Send) for s in sends)
    assert _sent_nodes(sends) == ["estimate_task_hours"] * 3
    assert [s.arg["task"] for s in sends] == ["Login", "Reset", "Index"]
    assert sends[0].arg["module"] == "Auth"


def test_fan_out_with_no_approved_tasks_routes_to_the_join(monkeypatch) -> None:
    from app.domain.graph.build_live import fan_out_hours

    _settings(monkeypatch)
    assert fan_out_hours({}) == "recover_and_handover"
    assert fan_out_hours({"approved_modules": []}) == "recover_and_handover"
    assert fan_out_hours({"approved_modules": [{"name": "M", "tasks": []}]}) == (
        "recover_and_handover"
    )


def test_fan_out_skips_tasks_with_no_name(monkeypatch) -> None:
    from app.domain.graph.build_live import fan_out_hours

    _settings(monkeypatch)
    sends = fan_out_hours({"approved_modules": [{"name": "M", "tasks": [{"name": ""}]}]})
    assert sends == "recover_and_handover"


def test_the_exit_router_honours_want_proposal_and_the_flag(monkeypatch) -> None:
    from app.domain.graph.build_live import route_after_gate2

    _settings(monkeypatch, GRAPH_PROPOSAL_ENABLED=True)
    assert route_after_gate2({"gate2_decision": {"want_proposal": True}}) == "proposal"
    assert route_after_gate2({"gate2_decision": {"want_proposal": False}}) == "end"
    assert route_after_gate2({}) == "end"

    _settings(monkeypatch, GRAPH_PROPOSAL_ENABLED=False)
    assert route_after_gate2({"gate2_decision": {"want_proposal": True}}) == "end"


def test_the_live_graph_compiles_the_agent_topology() -> None:
    graph = build_live_graph(None)
    nodes = set(graph.get_graph().nodes)
    for expected in (
        "classifier_agent",
        "structure_agent",
        "human_gate_structure",
        "estimate_task_hours",
        "recover_and_handover",
        "analysis_agent",
        "human_gate_analysis",
        "proposal_agent",
    ):
        assert expected in nodes, f"live graph is missing {expected!r}"


def test_the_prework_graph_still_compiles_its_own_topology() -> None:
    graph = build_graph(None)
    nodes = set(graph.get_graph().nodes)
    for expected in (
        "extract_requirements",
        "classify_components",
        "search_budgets",
        "generate_estimate",
        "validate_and_consolidate",
    ):
        assert expected in nodes
    # The live nodes must not leak into the pre-work graph: the fifth tab depends
    # on this exact topology.
    assert "classifier_agent" not in nodes
