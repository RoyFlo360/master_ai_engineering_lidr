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
        exercises/session-13/sample_transcript_complex.txt \\
        --out exercises/session-13/example_run_complex.txt

    # Partial-offline smoke: no DB, canned retrieval (still needs OPENAI_API_KEY
    # for the extract/classify/generate LLM nodes)
    uv run python scripts/run_graph_s13.py --memory --stub

``--stub`` swaps the real retrieval for the offline reference stub
(``exercises/session-12/reference_retrieval.py``) so ``search_budgets`` needs no
database. The real path needs the historical-task corpus ingested
(``scripts/build_task_corpus.py --ingest``).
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


async def _main_async(args: argparse.Namespace) -> int:
    transcript_path = Path(args.transcript)
    if not transcript_path.is_file():
        print(f"ERROR: transcript not found: {transcript_path}", file=sys.stderr)
        return 1
    transcript = transcript_path.read_text(encoding="utf-8-sig")
    estimation_id = args.estimation_id or f"s13-{transcript_path.stem}"

    from app.domain.graph.observability import configure_logfire

    configure_logfire()  # no FastAPI app in the CLI; spans + httpx only
    if args.stub:
        _install_stub_backend()

    print(f"transcript    : {transcript_path}")
    print(f"checkpointer  : {'MemorySaver' if args.memory else 'AsyncPostgresSaver'}")
    print(f"retrieval     : {'stub (offline)' if args.stub else 'real retrieve()'}")
    print(f"estimation_id : {estimation_id}\n")

    state, meta = await _run_graph(
        transcript=transcript, estimation_id=estimation_id, memory=args.memory
    )
    rendered = _render(state)
    print(rendered)
    if args.out:
        Path(args.out).write_text(rendered + "\n", encoding="utf-8")
        print(f"\n(run written to {args.out})")

    if not args.no_export:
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
        "--export-dir", default=str(DEFAULT_EXPORT_ROOT), help="Root for the run bundle."
    )
    parser.add_argument("--no-export", action="store_true", help="Do not write the run bundle.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
