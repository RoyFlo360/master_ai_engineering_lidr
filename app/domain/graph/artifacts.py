"""Deterministic run-artifact builders (Session 13).

The **pure** builders (``to_mermaid``, ``to_dot``, ``trace_records``,
``render_run_report``) turn a terminal graph state plus run metadata into stable
strings; ``write_bundle`` is the single writer that lays them onto disk. Routers
never call any of this — the CLI and the Streamlit tab do (``rules/development.md``:
routers do not do file I/O).

Determinism: same state + same topology produce the same ``.mmd`` / ``.dot`` /
``trace.jsonl`` bytes. Timestamps live in ``meta`` and are not asserted by tests.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.domain.graph.build import STATIC_TOPOLOGY

_END_NODES = {"START", "END", "validated", "needs_review"}


def _topology(topology: dict | None) -> dict:
    return topology if topology is not None else STATIC_TOPOLOGY


def to_mermaid(topology: dict | None = None) -> str:
    """Render the compiled topology as a Mermaid ``flowchart``."""
    topo = _topology(topology)
    lines = ["flowchart TD"]
    for node in topo["nodes"]:
        lines.append(f"  {node}[{node}]")
    for src, dst in topo["edges"]:
        for special in (src, dst):
            if special in _END_NODES:
                shape = f"  {special}([{special}])"
                if shape not in lines:
                    lines.append(shape)
        lines.append(f"  {src} --> {dst}")
    return "\n".join(lines) + "\n"


def to_dot(topology: dict | None = None) -> str:
    """Render the compiled topology as Graphviz DOT."""
    topo = _topology(topology)
    lines = ["digraph estimation_graph {", "  rankdir=LR;"]
    for node in topo["nodes"]:
        lines.append(f'  "{node}";')
    for src, dst in topo["edges"]:
        lines.append(f'  "{src}" -> "{dst}";')
    lines.append("}")
    return "\n".join(lines) + "\n"


def trace_records(state: dict) -> list[dict]:
    """One record per node event, in execution order."""
    return [
        {"node": e.get("node"), "label": e.get("label"), "message": e.get("message")}
        for e in (state.get("events") or [])
    ]


def _md_list(items: list[str], empty: str = "_(none)_") -> str:
    if not items:
        return empty
    return "\n".join(f"- {item}" for item in items)


def render_run_report(state: dict, meta: dict | None = None) -> str:
    """Render a human-readable markdown report of one run."""
    meta = meta or {}
    estimate = state.get("estimate") or {}
    estimate_rows = []
    for component in estimate.get("components") or []:
        hours = component.get("estimated_hours")
        hours_text = f"{hours}h" if hours is not None else "unbudgeted"
        estimate_rows.append(f"- {component.get('name')}: {hours_text} — {component.get('rationale', '')}")
    matches = [
        f"- {m.get('component')}: {m.get('amount'):.0f}h (ref {m.get('reference_budget_id')}, distance {m.get('distance')})"
        for m in (state.get("budget_matches") or [])
    ]
    events = [
        f"- {e.get('node')}: {e.get('message')}" for e in (state.get("events") or [])
    ]
    lines = [
        "# Session 13 — estimation graph run",
        "",
        f"- estimation_id: {state.get('estimation_id')}",
        f"- status: {state.get('status')}",
        f"- checkpointer: {meta.get('checkpointer', 'unknown')}",
        f"- duration_ms: {meta.get('duration_ms', 'n/a')}",
        "",
        "## Requirements",
        _md_list(state.get("requirements") or []),
        "",
        "## Components",
        _md_list([f"{c.get('name')} [{c.get('category')}]" for c in (state.get("components") or [])]),
        "",
        "## Budget matches",
        _md_list(matches),
        "",
        "## Estimate",
        _md_list(estimate_rows),
        "",
        f"**Total: {estimate.get('total_hours')}h (confidence {estimate.get('confidence')})**",
        "",
        "## Node trace",
        _md_list(events),
        "",
        "## Errors / issues",
        _md_list(state.get("errors") or []),
        "",
    ]
    return "\n".join(lines)


def write_bundle(run_dir: Path, state: dict, meta: dict | None = None) -> list[Path]:
    """Write the full run bundle into ``run_dir``; return the paths written."""
    meta = meta or {}
    run_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def _write(name: str, text: str) -> None:
        path = run_dir / name
        path.write_text(text, encoding="utf-8")
        written.append(path)

    _write("logs.txt", meta.get("log") or "(no console log captured)\n")
    _write("run_state.json", json.dumps(state, indent=2, ensure_ascii=False, default=str) + "\n")
    records = trace_records(state)
    _write("trace.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    _write("graph.mmd", to_mermaid())
    _write("graph.dot", to_dot())
    _write("run_path.mmd", _executed_path_mermaid(state, meta))
    _write("run_report.md", render_run_report(state, meta))
    _write(
        "checkpoint.txt",
        f"estimation_id: {state.get('estimation_id')}\n"
        f"checkpointer: {meta.get('checkpointer', 'unknown')}\n"
        f"thread_id: {state.get('estimation_id')}\n",
    )
    return written


def _executed_path_mermaid(state: dict, meta: dict) -> str:
    """A Mermaid path of the nodes that actually ran, with durations."""
    durations = meta.get("node_durations") or {}
    lines = ["flowchart LR", "  START([START])"]
    previous = "START"
    for event in state.get("events") or []:
        node = event.get("node", "?")
        duration = durations.get(node)
        label = f"{node}\\n{duration}ms" if duration is not None else node
        lines.append(f'  {node}["{label}"]')
        lines.append(f"  {previous} --> {node}")
        previous = node
    lines.append(f"  {previous} --> END([END])")
    return "\n".join(lines) + "\n"
