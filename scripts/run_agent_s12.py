#!/usr/bin/env python3
"""Session 12 — run the hand-written estimation agent over a transcript.

This is the deliverable generator: it feeds a meeting transcript to the manual
agent loop (``app/generation/agentic/agent_loop.py``), prints the step-by-step
trace (reasoning -> action -> observation) and the final structured estimate, and
optionally writes them to a file.

Cost discipline: debug the LOOP MECHANICS cheaply first with a small model and the
simple transcript, then switch to the configured model for the real run.

    uv run python scripts/run_agent_s12.py exercises/session-12/sample_transcript_simple.txt \\
        --model gpt-5-mini --effort low

``search_budgets`` wraps the real retrieval pipeline, so a real run needs the stack
up and the corpus ingested. This CLI is not a pytest case: it spends money.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import get_settings  # noqa: E402
from app.dependencies import get_async_openai_client  # noqa: E402
from app.generation.agentic.agent_loop import run_estimation_agent  # noqa: E402
from app.generation.agentic.agent_schemas import AgentRunResult  # noqa: E402
from app.prompts.loader import render_agent_prompt  # noqa: E402
from app.services.llm_wrapper import _estimate_cost  # noqa: E402


def _render(result: AgentRunResult) -> str:
    lines = [
        "=" * 78,
        "AGENT TRACE",
        "=" * 78,
        result.trace.render(),
        "",
        "=" * 78,
        f"FINAL ESTIMATE  (iterations={result.iterations}, stopped={result.stopped_reason})",
        "=" * 78,
    ]
    estimate = result.estimate
    if estimate is None:
        lines.append(result.message or "(the agent stopped without producing a structured estimate)")
        return "\n".join(lines)

    for component in estimate.components:
        cited = ", ".join(str(c) for c in component.cited_chunk_ids) or "none"
        lines.append(f"  - {component.name}: {component.estimated_hours}h  [sources: {cited}]")
        lines.append(f"      {component.rationale}")
    lines.append("")
    lines.append(f"  TOTAL: {estimate.total_hours}h    confidence: {estimate.confidence}")
    if estimate.assumptions:
        lines.append("  assumptions:")
        for assumption in estimate.assumptions:
            lines.append(f"    . {assumption}")
    return "\n".join(lines)


async def _main_async(args: argparse.Namespace) -> int:
    transcript_path = Path(args.transcript)
    if not transcript_path.is_file():
        print(f"ERROR: transcript not found: {transcript_path}", file=sys.stderr)
        return 1

    client = get_async_openai_client()
    if client is None:
        print(
            "ERROR: OPENAI_API_KEY is not set - the agent needs the OpenAI Responses API.",
            file=sys.stderr,
        )
        return 1

    system_prompt, final_instruction = render_agent_prompt()
    transcript = transcript_path.read_text(encoding="utf-8-sig")

    print(f"transcript : {transcript_path}")
    print(f"model      : {args.model}   effort: {args.effort}")
    print()

    result = await run_estimation_agent(
        transcript,
        client=client,
        model=args.model,
        system_prompt=system_prompt,
        final_instruction=final_instruction,
        reasoning_effort=args.effort,
        max_iterations=args.max_iterations,
    )

    rendered = _render(result)
    print(rendered)

    if result.usage is not None:
        cost = _estimate_cost(args.model, result.usage.tokens_in, result.usage.tokens_out)
        print(
            f"\ntokens: in={result.usage.tokens_in} out={result.usage.tokens_out} "
            f"cost=${cost:.6f}"
        )

    if args.out:
        Path(args.out).write_text(rendered + "\n", encoding="utf-8")
        print(f"\n(trace written to {args.out})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run the Session 12 estimation agent.")
    parser.add_argument("transcript", help="Path to a meeting transcript .txt file.")
    parser.add_argument("--model", default=settings.AGENT_MODEL)
    parser.add_argument("--effort", default=settings.AGENT_REASONING_EFFORT,
                        choices=["minimal", "low", "medium", "high"])
    parser.add_argument("--max-iterations", type=int, default=settings.AGENT_MAX_ITERATIONS)
    parser.add_argument("--out", help="Write the rendered trace + estimate to this file.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
