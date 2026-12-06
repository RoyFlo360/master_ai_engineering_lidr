#!/usr/bin/env python3
"""Session 13 — run the estimation graph over a transcript, end to end.

Drives the compiled LangGraph ``StateGraph`` sequentially:

    extract_requirements → classify_components → search_budgets
      → generate_estimate → validate_and_consolidate

and prints the terminal state (requirements → components → budget matches →
estimate → status). With ``--out`` it writes a human-readable run; unless
``--no-export`` it also writes the full artifact bundle into
``exercises/session-13/runs/<timestamp>-<id>/`` (``logs.txt``, ``trace.jsonl``,
``graph.mmd``, ``graph.dot``, ``run_report.md``, ``run_state.json``,
``checkpoint.txt``).

Variants::

    # Deliverable run: real retrieval + Postgres checkpointer + Logfire
    docker compose exec api uv run python scripts/run_graph_s13.py \\
        --transcript exercises/session-13/sample_transcript_complex.txt \\
        --out exercises/session-13/example_run_complex.txt

    # The LIVE flow (two human gates): auto-approve both gates for a recorded trace
    docker compose exec api uv run python scripts/run_graph_s13.py --live \\
        --transcript exercises/session-13/demo_ciclo_completo.txt --decision approve \\
        --out exercises/session-13/demo_ciclo_completo_run.txt

    # Partial-offline smoke: no DB, canned retrieval (still needs OPENAI_API_KEY
    # for the extract/classify/generate LLM nodes)
    uv run python scripts/run_graph_s13.py --memory --stub

``--live`` drives the multi-agent graph (``build_live_graph``) instead of the pre-work
one; it pauses at gate 1 (structure) and gate 2 (final), and ``--decision`` answers
each pause so the run can finish unattended. ``--stub`` swaps the real retrieval for
the offline reference stub so retrieval needs no database.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "sample_transcript_complex.txt"
LIVE_DEFAULT_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "demo_ciclo_completo.txt"
FALLBACK_TRANSCRIPT = REPO_ROOT / "exercises" / "session-12" / "sample_transcript_complex.txt"
STUB_PATH = REPO_ROOT / "exercises" / "session-12" / "reference_retrieval.py"
DEFAULT_EXPORT_ROOT = REPO_ROOT / "exercises" / "session-13" / "runs"


def _install_stub_backend() -> None:
    """Monkeypatch the graph's retrieval factory with the offline reference stub."""
    spec = importlib.util.spec_from_file_location("s13_reference_retrieval", STUB_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f"Could not load stub retrieval from {STUB_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def _factory(*args, **kwargs):
        async def _backend(query: str, sectors: list[str] | None) -> list[dict]:
            filters = {"sectors": sectors} if sectors else None
            return module.search_budgets_stub(query, filters)

        return _backend

    from app.generation.rag import agent_retrieval

    agent_retrieval.make_retrieval_backend = _factory  # type: ignore[assignment]


def _render(state: dict) -> str:
    lines = [
        "=" * 78,
        "SESSION 13 — ESTIMATION GRAPH RUN",
        "=" * 78,
        f"estimation_id : {state.get('estimation_id')}",
        f"status        : {state.get('status')}",
        "",
        "REQUIREMENTS",
    ]
    for r in state.get("requirements") or []:
        lines.append(f"  - {r}")
    lines += ["", "COMPONENTS"]
    for c in state.get("components") or []:
        lines.append(f"  - {c.get('name')} [{c.get('category')}]")
    lines += ["", "BUDGET MATCHES (accumulator field)"]
    for m in state.get("budget_matches") or []:
        lines.append(
            f"  - {m.get('component')}: {float(m.get('amount', 0)):.0f}h "
            f"(ref {m.get('reference_budget_id')}, distance {m.get('distance')})"
        )
    lines.append(f"  ({len(state.get('budget_matches') or [])} matches total)")
    lines += ["", "ESTIMATE"]
    estimate = state.get("estimate") or {}
    for c in estimate.get("components") or []:
        hours = c.get("estimated_hours")
        hours_text = f"{hours}h" if hours is not None else "unbudgeted"
        lines.append(f"  - {c.get('name')}: {hours_text} — {c.get('rationale', '')}")
    lines.append(f"  TOTAL: {estimate.get('total_hours')}h (confidence {estimate.get('confidence')})")
    node_events = state.get("events") or []
    if node_events:
        lines += ["", "NODE TRACE"]
        lines += [f"  - {e.get('node')}: {e.get('message')}" for e in node_events]
    errors = state.get("errors") or []
    if errors:
        lines += ["", "ERRORS / ISSUES"]
        lines += [f"  - {e}" for e in errors]
    return "\n".join(lines)


def _log_text(state: dict, meta: dict) -> str:
    lines = [
        f"estimation_id: {state.get('estimation_id')}",
        f"checkpointer: {meta.get('checkpointer')}",
        f"status: {state.get('status')}",
        f"duration_ms: {meta.get('duration_ms')}",
        "",
        "node trace:",
    ]
    lines += [f"  {e.get('node')}: {e.get('message')}" for e in (state.get("events") or [])]
    lines += ["", "errors:"] + [f"  {e}" for e in (state.get("errors") or [])]
    return "\n".join(lines) + "\n"


async def _run_graph(*, transcript: str, estimation_id: str, memory: bool):
    import time

    from app.domain.graph.build import build_graph

    started = time.perf_counter()
    config = {"configurable": {"thread_id": estimation_id}}
    payload = {"transcript": transcript, "estimation_id": estimation_id}
    if memory:
        from langgraph.checkpoint.memory import MemorySaver

        graph = build_graph(MemorySaver())
        state = await graph.ainvoke(payload, config)
        kind = "memory"
    else:
        from app.domain.graph.checkpointer import open_checkpointer

        async with open_checkpointer() as checkpointer:
            graph = build_graph(checkpointer)
            state = await graph.ainvoke(payload, config)
        kind = "postgres"
    duration_ms = int(max(0.0, (time.perf_counter() - started) * 1000))
    return state, {"checkpointer": kind, "duration_ms": duration_ms}


def _export_live_bundle(state: dict, export_root: Path, *, decisions: list[dict]) -> Path:
    """Write a live run's bundle with the tab's own writer.

    One writer for both surfaces: a CLI run and a UI run must leave the same five
    files, or "the trace is in exercises/session-13/runs" would be true of one and not
    the other.
    """
    body = dict(state)
    body.setdefault("state", "completed")
    if decisions:
        body.setdefault("activity", [])
    from streamlit_live_graph_tab import export_run_bundle

    return export_run_bundle(body, export_root=export_root)


def resume_decision_for(gate: str, action: str, *, want_proposal: bool = False) -> dict:
    """The resume payload for one gate, from the CLI's ``--decision``.

    Two gates, two shapes: gate 1 approves (or refuses) the proposed structure; gate 2
    validates (or rejects) the estimate and decides whether to draft the proposal.
    An unknown gate raises rather than guessing - a wrong payload would resume the
    graph down the wrong branch.
    """
    if gate == "structure_review":
        return {"approved": action != "reject"}
    if gate == "final_review":
        return {"validated": action != "reject", "want_proposal": want_proposal}
    raise ValueError(f"unknown gate {gate!r}")


def _render_live(state: dict, decisions: list[dict]) -> str:
    """A human-readable rendering of the live run's terminal state."""
    estimate = state.get("estimate") or {}
    lines = [
        "LIVE GRAPH (supervisor flow with two human gates)",
        "",
        f"estimation_id : {state.get('estimation_id')}",
        f"status        : {state.get('status')}",
        f"complexity    : {state.get('complexity')}",
        "",
        "modules -> tasks -> hours:",
    ]
    for module in estimate.get("modules") or []:
        lines.append(f"  {module.get('name')}:")
        for task in module.get("tasks") or []:
            hours = task.get("estimated_hours")
            lines.append(
                f"    - {task.get('name')}: "
                + (f"{hours}h" if hours is not None else "NO MATCH (flagged)")
            )
    lines += [
        "",
        f"total_hours   : {estimate.get('total_hours')}",
        f"grounded      : {estimate.get('grounded_task_ratio')}",
        f"confidence    : {estimate.get('confidence')}",
        "",
        "human decisions:",
    ]
    lines += [f"  {d}" for d in decisions] or ["  (none)"]
    report = state.get("analysis_report") or {}
    if report:
        lines += ["", "reliability report:", f"  {report.get('summary')}"]
    proposal = state.get("proposal") or {}
    if proposal:
        lines += ["", f"proposal: {proposal.get('title')}"]
    lines += ["", "events:"] + [f"  {e.get('node')}: {e.get('message')}" for e in (state.get("events") or [])]
    lines += ["", "errors:"] + [f"  {e}" for e in (state.get("errors") or [])]
    return "\n".join(lines) + "\n"


async def _run_live_graph(
    *, transcript: str, estimation_id: str, memory: bool, action: str, want_proposal: bool
):
    """Drive the live graph, answering every gate with ``action`` until it ends."""
    import time

    from langgraph.types import Command

    from app.domain.graph.build_live import build_live_graph

    started = time.perf_counter()
    config = {"configurable": {"thread_id": f"s13l:{estimation_id}"}}
    payload = {"transcript": transcript, "estimation_id": estimation_id}
    decisions: list[dict] = []

    async def _drive(graph) -> dict:
        await graph.ainvoke(payload, config)
        snapshot = await graph.aget_state(config)
        # Two gates, so four resumes is a generous ceiling; a loop that exceeded it
        # would be a routing bug, and silently spinning is worse than stopping.
        for _ in range(4):
            if not getattr(snapshot, "next", None):
                break
            interrupts = getattr(snapshot, "interrupts", None) or ()
            if not interrupts:
                break
            gate = (getattr(interrupts[0], "value", None) or {}).get("gate", "unknown")
            decision = resume_decision_for(gate, action, want_proposal=want_proposal)
            decisions.append({"gate": gate, "decision": decision})
            await graph.ainvoke(Command(resume=decision), config)
            snapshot = await graph.aget_state(config)
        return snapshot.values

    if memory:
        from langgraph.checkpoint.memory import MemorySaver

        state = await _drive(build_live_graph(MemorySaver()))
        kind = "memory"
    else:
        from app.domain.graph.checkpointer import open_checkpointer

        async with open_checkpointer() as checkpointer:
            state = await _drive(build_live_graph(checkpointer))
        kind = "postgres"
    duration_ms = int(max(0.0, (time.perf_counter() - started) * 1000))
    return state, {"checkpointer": kind, "duration_ms": duration_ms, "decisions": decisions}


async def _main_async(args: argparse.Namespace) -> int:
    transcript_path = Path(args.transcript)
    if not transcript_path.is_file():
        print(f"ERROR: transcript not found: {transcript_path}", file=sys.stderr)
        return 1
    transcript = transcript_path.read_text(encoding="utf-8-sig")
    # The LIVE thread id is namespaced here (``s13l:<id>``), so the estimation_id
    # itself must stay bare — using ``s13l-<stem>`` produced ``s13l:s13l-<stem>``.
    # The pre-work flow has no prefix of its own, so it keeps its ``s13-`` tag.
    estimation_id = args.estimation_id or (
        transcript_path.stem if args.live else f"s13-{transcript_path.stem}"
    )

    from app.domain.graph.observability import configure_logfire

    configure_logfire()  # no FastAPI app in the CLI; spans + httpx only
    if args.stub:
        _install_stub_backend()

    print(f"transcript    : {transcript_path}")
    print(f"flow          : {'live (two human gates)' if args.live else 'pre-work'}")
    print(f"checkpointer  : {'MemorySaver' if args.memory else 'AsyncPostgresSaver'}")
    print(f"retrieval     : {'stub (offline)' if args.stub else 'real retrieve()'}")
    print(f"estimation_id : {estimation_id}\n")

    if args.live:
        state, meta = await _run_live_graph(
            transcript=transcript,
            estimation_id=estimation_id,
            memory=args.memory,
            action=args.decision,
            want_proposal=args.proposal,
        )
        rendered = _render_live(state, meta.get("decisions") or [])
    else:
        state, meta = await _run_graph(
            transcript=transcript, estimation_id=estimation_id, memory=args.memory
        )
        rendered = _render(state)
    print(rendered)
    if args.out:
        Path(args.out).write_text(rendered + "\n", encoding="utf-8")
        print(f"\n(run written to {args.out})")

    if not args.no_export:
        if args.live:
            # The pre-work writer renders `components`/`budget_matches`, which the live
            # flow does not have — its bundle carries modules, the estimation report
            # and the node trace instead. Same writer as the sixth tab, so a CLI and a
            # UI run leave identical artifacts.
            run_dir = _export_live_bundle(
                state, Path(args.export_dir), decisions=meta.get("decisions") or []
            )
            print(f"(bundle written to {run_dir}: 5 files)")
        else:
            from app.domain.graph.artifacts import write_bundle

            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            run_dir = Path(args.export_dir) / f"{stamp}-{estimation_id}"
            meta["log"] = _log_text(state, meta)
            written = write_bundle(run_dir, state, meta)
            print(f"(bundle written to {run_dir}: {len(written)} files)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Session 13 estimation graph.")
    parser.add_argument(
        "--transcript",
        default=str(DEFAULT_TRANSCRIPT if DEFAULT_TRANSCRIPT.is_file() else FALLBACK_TRANSCRIPT),
        help="Path to a meeting transcript .txt.",
    )
    parser.add_argument("--estimation-id", help="thread_id for the checkpointer (default derived).")
    parser.add_argument(
        "--memory",
        action="store_true",
        help="Use an in-process MemorySaver instead of the Postgres checkpointer.",
    )
    parser.add_argument(
        "--stub",
        action="store_true",
        help="Use the offline reference retrieval stub (no database for search_budgets).",
    )
    parser.add_argument("--out", help="Write the rendered run to this file.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Drive the live multi-agent graph (two human gates) instead of the pre-work one.",
    )
    parser.add_argument(
        "--decision",
        choices=("approve", "adjust", "reject"),
        default="approve",
        help="Answer each human gate with this decision (default approve).",
    )
    parser.add_argument(
        "--proposal",
        action="store_true",
        help="At the final gate, also draft the bonus commercial proposal.",
    )
    parser.add_argument(
        "--export-dir", default=str(DEFAULT_EXPORT_ROOT), help="Root for the run bundle."
    )
    parser.add_argument("--no-export", action="store_true", help="Do not write the run bundle.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
