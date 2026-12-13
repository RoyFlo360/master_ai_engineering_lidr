#!/usr/bin/env python3
"""Session 14 — run the SUPERVISOR flow over a transcript, end to end.

Drives the Session-14 multi-agent graph: a hand-built router that picks the next
specialist at runtime, four least-privilege agents, and a confidence-triggered human gate.
It prints the routing history, the audit trail, the review outcome and the estimate.

Variants::

    # Deliverable run: real retrieval + Postgres checkpointer, auto-approve the gate
    docker compose exec api uv run python scripts/run_supervisor_s14.py \\
        --transcript exercises/session-14/sample_transcript_edge_case.txt \\
        --decision approve \\
        --out exercises/session-14/example_run_edge_case.txt

    # Offline smoke: MemorySaver, one run, prints the routing + audit trail
    uv run python scripts/run_supervisor_s14.py --memory --decision approve

``--decision`` answers the gate the way a human would: ``approve`` ships the estimate,
``reject`` keeps it as evidence with ``status=rejected``, ``adjust`` merges an override
file's fields first. A run that never trips a trigger completes without pausing.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

KIT = REPO_ROOT / "exercises" / "session-14"
DEFAULT_TRANSCRIPT = KIT / "sample_transcript_edge_case.txt"
FALLBACK_TRANSCRIPT = REPO_ROOT / "exercises" / "session-13" / "demo_ciclo_completo.txt"
DEFAULT_EXPORT_ROOT = KIT / "runs"


def resume_payload(decision: str, *, overrides: dict | None = None) -> dict:
    """The typed resume body the route accepts, from the CLI's ``--decision``."""
    payload: dict = {"decision": decision}
    if decision == "adjust" and overrides:
        payload["estimate_overrides"] = overrides
    return payload


def render(state: dict, meta: dict) -> str:
    """Public rendering: the terminal state plus the decisions the run took."""
    return _render(state, meta.get("decisions") or [])


def _render(state: dict, decisions: list[dict]) -> str:
    """Human-readable rendering of the terminal state."""
    estimate = state.get("estimate") or {}
    lines = [
        "SUPERVISOR FLOW (multi-agent, confidence-triggered human gate)",
        "",
        f"estimation_id : {state.get('estimation_id')}",
        f"status        : {state.get('status')}",
        f"confidence    : {state.get('confidence')}",
        "",
        "ROUTING (who decided, and why):",
    ]
    for row in state.get("routing_history") or []:
        lines.append(
            f"  step {row.get('step')}: -> {row.get('next_agent')} "
            f"[{row.get('source')}] {row.get('reason')}"
        )
    lines += ["", "AUDIT TRAIL (agent / action / outcome):"]
    for row in state.get("agent_contributions") or []:
        outcome = row.get("outcome")
        mark = "[DENIED]" if outcome == "denied" else outcome
        lines.append(
            f"  step {row.get('step')} {row.get('agent')} {row.get('action')} -> {mark}"
        )
    lines += ["", "HUMAN DECISIONS:"] + [f"  {d}" for d in decisions] or ["  (none)"]
    lines += [
        "",
        f"total_hours   : {estimate.get('total_hours')}",
        f"confidence    : {estimate.get('confidence')}",
        "",
        "errors:",
    ] + [f"  {e}" for e in (state.get("errors") or [])]
    return "\n".join(lines) + "\n"


async def _run(*, transcript: str, estimation_id: str, memory: bool, decision: str,
               overrides: dict | None, compete: bool = False, persist: bool = False):
    """Invoke the graph; resume the gate with the CLI's decision if it pauses."""
    from langgraph.types import Command

    from app.domain.graph.supervisor.build import build_supervisor_graph

    config = {"configurable": {"thread_id": f"s14:{estimation_id}"}}
    payload = {"transcript": transcript, "estimation_id": estimation_id}
    decisions: list[dict] = []
    build_kwargs = {"competitive": compete, "sandboxed": persist}

    async def _drive(graph):
        await graph.ainvoke(payload, config)
        snapshot = await graph.aget_state(config)
        # One gate, so two resumes is a generous ceiling; a loop that exceeded it would be
        # a routing bug, and silently spinning is worse than stopping.
        for _ in range(3):
            if not getattr(snapshot, "next", None):
                break
            body = resume_payload(decision, overrides=overrides)
            decisions.append(body)
            await graph.ainvoke(Command(resume=body), config)
            snapshot = await graph.aget_state(config)
        return snapshot.values

    if memory:
        from langgraph.checkpoint.memory import MemorySaver

        state = await _drive(build_supervisor_graph(MemorySaver(), **build_kwargs))
        kind = "memory"
    else:
        from app.domain.graph.checkpointer import open_checkpointer

        async with open_checkpointer() as checkpointer:
            state = await _drive(build_supervisor_graph(checkpointer, **build_kwargs))
        kind = "postgres"
    return state, {"checkpointer": kind, "decisions": decisions}


# --------------------------------------------------------------------------- #
# --scripted: the automated e2e that mocks the HUMAN (no key, no network)      #
# --------------------------------------------------------------------------- #
class _ScriptedLLM:
    """A deterministic stand-in for LLMWrapper, answering by `response_model`.

    It walks the routing ladder in order so the run exercises the real graph: the
    router, the gate, `guarded_dispatch`, every reducer. Only the external model is
    replaced — that is what makes the artifact free and reproducible.
    """

    LADDER = [
        "requirements_extractor",
        "budget_searcher",
        "estimate_generator",
        "coherence_validator",
        "finish",
    ]

    def __init__(self, *, grounded: bool = True) -> None:
        self.grounded = grounded
        self._routes = 0

    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        from app.domain.graph.schemas import (
            ComponentClassification,
            ComponentEstimate,
            ComponentModel,
            ConsolidatedEstimate,
            RequirementsExtraction,
            SupervisorDecision,
        )

        if response_model is SupervisorDecision:
            target = self.LADDER[min(self._routes, len(self.LADDER) - 1)]
            self._routes += 1
            return SupervisorDecision(next_agent=target, reason=f"scripted step {self._routes}"), {}
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(
                requirements=[
                    "supplier onboarding with bank details",
                    "invoice upload with OCR extraction",
                    "two-level approval workflow",
                    "read-only export to the ERP",
                    "spend reporting by supplier and month",
                ]
            ), {}
        if response_model is ComponentClassification:
            return (
                ComponentClassification(
                    components=[
                        ComponentModel(name="Supplier registry", category="backend"),
                        ComponentModel(name="Invoice OCR intake", category="integration"),
                        ComponentModel(name="Approval workflow", category="backend"),
                        ComponentModel(name="ERP export", category="integration"),
                        ComponentModel(name="Spend reporting", category="analytics"),
                    ]
                ),
                {},
            )
        if response_model is ConsolidatedEstimate:
            hours = 320 if self.grounded else None
            return (
                ConsolidatedEstimate(
                    components=[
                        ComponentEstimate(
                            name="Supplier registry", estimated_hours=hours, rationale="scripted"
                        )
                    ],
                    total_hours=hours or 0,
                    confidence="high" if self.grounded else "low",
                    reasoning="scripted consolidation",
                ),
                {},
            )
        raise AssertionError(f"scripted LLM cannot answer {response_model!r}")


@contextlib.contextmanager
def _scripted_dependencies(grounded: bool = True):
    """Swap the model and retrieval seams, then restore them.

    Nothing else is replaced: the graph, the privilege table, the gate and the reducers
    are the production ones.
    """
    import app.config as config_mod
    import app.dependencies as deps
    from app.config import Settings
    from app.domain.graph.supervisor import agents as agents_mod

    settings = Settings(
        _env_file=None,
        DEEPSEEK_API_KEY="scripted",
        SUPERVISOR_CONFIDENCE_THRESHOLD=0.6,
    )
    wrapper = _ScriptedLLM(grounded=grounded)

    async def _scripted_backend(search_args):
        if not grounded:
            return []
        return [
            {
                "id": 1,
                "content_preview": "scripted analogous task",
                "sector": "finance",
                "project_year": 2024,
                "budget_id": "B-SCRIPTED",
                "estimated_hours": 280.0,
                "distance": 0.18,
            }
        ]

    saved = {
        "get_settings": config_mod.get_settings,
        "get_llm_wrapper": deps.get_llm_wrapper,
        "make_args_backend": agents_mod.make_args_backend,
    }
    config_mod.get_settings = lambda: settings
    deps.get_llm_wrapper = lambda: wrapper
    agents_mod.make_args_backend = lambda *a, **k: _scripted_backend
    try:
        yield wrapper
    finally:
        config_mod.get_settings = saved["get_settings"]
        deps.get_llm_wrapper = saved["get_llm_wrapper"]
        agents_mod.make_args_backend = saved["make_args_backend"]


async def run_scripted(*, estimation_id: str = "mocked", decision: str = "approve"):
    """Run the graph end to end with a scripted model and a MOCKED human decision.

    This is the brief's "automated e2e, mocking the human in the loop": the graph pauses
    at the gate exactly as in production, and the human's answer is supplied by the
    caller rather than by a person. No provider is called and no key is needed.
    """
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command

    from app.domain.graph.supervisor.build import build_supervisor_graph

    transcript = (
        "Scripted session-14 run: a supplier portal with invoice OCR, a two-level "
        "approval workflow and a read-only ERP export. The scope is closed, the identity "
        "provider is standard and historical budgets exist for the components."
    )
    config = {"configurable": {"thread_id": f"s14:{estimation_id}"}}
    payload = {"transcript": transcript, "estimation_id": estimation_id}
    decisions: list[dict] = []

    async def _drive():
        graph = build_supervisor_graph(MemorySaver())
        await graph.ainvoke(payload, config)
        snapshot = await graph.aget_state(config)
        for _ in range(3):
            if not getattr(snapshot, "next", None):
                break
            body = resume_payload(decision)
            decisions.append(body)
            await graph.ainvoke(Command(resume=body), config)
            snapshot = await graph.aget_state(config)
        return snapshot.values

    with _scripted_dependencies(grounded=True):
        state = await _drive()
    return state, {"checkpointer": "memory (scripted)", "decisions": decisions, "scripted": True}


async def _main_async(args: argparse.Namespace) -> int:
    # --- the scripted e2e: mocked human, no key, no network ------------------ #
    if args.scripted:
        estimation_id = args.estimation_id or "mocked"
        print(f"mode          : scripted (the human is mocked, the graph is real)")
        print(f"decision      : {args.decision}")
        print(f"estimation_id : {estimation_id}\n")
        state, meta = await run_scripted(estimation_id=estimation_id, decision=args.decision)
        text = render(state, meta)
        print(text)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            print(f"\n(run written to {args.out})")
        return 0

    transcript_path = Path(args.transcript)
    if not transcript_path.is_file():
        print(f"ERROR: transcript not found: {transcript_path}", file=sys.stderr)
        return 1
    transcript = transcript_path.read_text(encoding="utf-8-sig")
    estimation_id = args.estimation_id or transcript_path.stem

    overrides = None
    if args.overrides:
        overrides = json.loads(Path(args.overrides).read_text(encoding="utf-8"))

    print(f"transcript    : {transcript_path}")
    print(f"checkpointer  : {'MemorySaver' if args.memory else 'AsyncPostgresSaver'}")
    print(f"decision      : {args.decision}")
    print(f"variant       : competitive={args.compete} · sandboxed={args.persist}")
    print(f"estimation_id : {estimation_id}\n")

    state, meta = await _run(
        transcript=transcript,
        estimation_id=estimation_id,
        memory=args.memory,
        decision=args.decision,
        overrides=overrides,
        compete=args.compete,
        persist=args.persist,
    )
    rendered = _render(state, meta["decisions"])
    print(rendered)
    if args.out:
        Path(args.out).write_text(rendered + "\n", encoding="utf-8")
        print(f"\n(run written to {args.out})")

    if not args.no_export:
        from streamlit_supervisor_tab import export_run_bundle

        body = dict(state)
        body.setdefault("state", "completed")
        # export_run_bundle stamps and names the run directory itself.
        run_dir = export_run_bundle(body, export_root=Path(args.export_dir))
        print(f"(bundle written to {run_dir})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Session 14 supervisor flow.")
    parser.add_argument(
        "--transcript",
        default=str(DEFAULT_TRANSCRIPT if DEFAULT_TRANSCRIPT.is_file() else FALLBACK_TRANSCRIPT),
        help="Path to a meeting transcript .txt.",
    )
    parser.add_argument("--estimation-id", help="thread_id for the checkpointer (default derived).")
    parser.add_argument(
        "--scripted",
        action="store_true",
        help="Automated end-to-end run with the HUMAN mocked: a deterministic stand-in "
        "for the model plus a scripted decision. No key, no network, no database.",
    )
    parser.add_argument(
        "--memory",
        action="store_true",
        help="Use an in-process MemorySaver instead of the Postgres checkpointer.",
    )
    parser.add_argument(
        "--decision",
        choices=("approve", "adjust", "reject"),
        default="approve",
        help="How to answer the human review gate (default approve).",
    )
    parser.add_argument(
        "--overrides",
        help="Path to a JSON file of estimate_overrides, used when --decision adjust.",
    )
    parser.add_argument(
        "--compete",
        action="store_true",
        help="Run the estimate step as a conservative-vs-aggressive competition (S14 live).",
    )
    parser.add_argument(
        "--persist",
        action="store_true",
        help="Append the sandboxed persistence agent after the gate (S14 live).",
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
