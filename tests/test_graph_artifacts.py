"""The run-artifact builders and writer (spec 027)."""

from __future__ import annotations

import json

from app.domain.graph.artifacts import (
    render_run_report,
    to_dot,
    to_mermaid,
    trace_records,
    write_bundle,
)


def _state() -> dict:
    return {
        "estimation_id": "s13-test",
        "status": "validated",
        "requirements": ["billing backend"],
        "components": [{"name": "Billing", "category": "backend"}],
        "budget_matches": [
            {"component": "Billing", "reference_budget_id": "B-1", "amount": 40.0, "distance": 0.1}
        ],
        "estimate": {
            "components": [{"name": "Billing", "estimated_hours": 40, "rationale": "median"}],
            "total_hours": 40,
            "confidence": "high",
            "reasoning": "x",
        },
        "errors": [],
        "events": [
            {"node": "extract_requirements", "label": "requirements", "message": "1"},
            {"node": "validate_and_consolidate", "label": "status", "message": "validated (0 issues)"},
        ],
    }


def test_mermaid_is_deterministic_and_has_edges() -> None:
    first = to_mermaid()
    assert first == to_mermaid()
    assert "flowchart TD" in first
    assert "extract_requirements --> classify_components" in first


def test_dot_is_a_digraph() -> None:
    dot = to_dot()
    assert dot.startswith("digraph")
    assert '"extract_requirements" -> "classify_components";' in dot


def test_trace_records_one_per_event() -> None:
    records = trace_records(_state())
    assert [r["node"] for r in records] == ["extract_requirements", "validate_and_consolidate"]


def test_run_report_names_the_run_and_total() -> None:
    report = render_run_report(_state(), {"checkpointer": "memory", "duration_ms": 12})
    assert "s13-test" in report
    assert "Total: 40h" in report
    assert "memory" in report


def test_write_bundle_lays_down_every_file(tmp_path) -> None:
    run_dir = tmp_path / "run"
    written = write_bundle(run_dir, _state(), {"checkpointer": "memory", "log": "log line\n"})
    names = {p.name for p in written}
    assert names == {
        "logs.txt",
        "run_state.json",
        "trace.jsonl",
        "graph.mmd",
        "graph.dot",
        "run_path.mmd",
        "run_report.md",
        "checkpoint.txt",
    }
    assert json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))["status"] == "validated"
    lines = (run_dir / "trace.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2


def test_write_bundle_is_idempotent_on_topology(tmp_path) -> None:
    a = tmp_path / "a"
    b = tmp_path / "b"
    write_bundle(a, _state(), {})
    write_bundle(b, _state(), {})
    assert (a / "graph.mmd").read_text(encoding="utf-8") == (b / "graph.mmd").read_text(encoding="utf-8")
    assert (a / "graph.dot").read_text(encoding="utf-8") == (b / "graph.dot").read_text(encoding="utf-8")
