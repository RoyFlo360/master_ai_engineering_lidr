"""Structural invariants the type system cannot express (Session 13)."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_nodes_do_not_import_the_agentic_package() -> None:
    # The graph is a rag/domain consumer; it must not reach into the S12 agent.
    assert "app.generation.agentic" not in _read("app/domain/graph/nodes.py")


def test_nodes_do_not_build_the_llm_wrapper_at_module_scope() -> None:
    # Nodes self-wire get_llm_wrapper locally so tests can monkeypatch it.
    source = _read("app/domain/graph/nodes.py")
    top = source.split('log = structlog.get_logger', 1)[0]
    assert "get_llm_wrapper" not in top


def test_graph_prompts_live_in_templates() -> None:
    # Prompt law: the node system prompts come from J2, not Python strings.
    assert "render_graph_system_prompt" in _read("app/domain/graph/nodes.py")
    for stage in ("extract", "classify", "estimate"):
        assert (REPO_ROOT / "app" / "prompts" / "graph" / "v1" / f"{stage}.j2").is_file()


def test_logfire_import_is_guarded_in_observability() -> None:
    # Importing the module must not fail when logfire is absent.
    source = _read("app/domain/graph/observability.py")
    assert "import logfire" in source
    assert "try:" in source
