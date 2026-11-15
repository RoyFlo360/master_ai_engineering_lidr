#!/usr/bin/env python3
"""Score the Session-11 generation samples with RAGAS.

Reads the JSON list written by ``scripts/eval_generation_s11.py`` and computes the
four metrics the baseline is defined by:

    faithfulness        — does the answer follow from the retrieved contexts?
    answer_relevancy    — does it answer the question that was asked?
    context_precision   — are the relevant chunks ranked first?
    context_recall      — did retrieval bring everything the reference needs?

and prints one row per query plus an averaged row.

Two hazards this file exists to contain:

* **The vertexai shim.** ``ragas`` 0.4.x imports
  ``langchain_community.chat_models.vertexai`` at module load, and
  ``langchain-community`` 0.4.2 no longer ships that module (verified
  ``ModuleNotFoundError``, 2026-11-15). :func:`_install_vertex_shim` registers a
  stub that raises only if something actually tries to *use* Vertex, which is the
  honest failure mode: the metrics run on the judge model the caller configured.
* **The lazy import.** ``ragas`` is heavy and pulls a large dependency tree, so it
  is imported inside the scoring function — after the shim — never at module
  import time. That keeps ``import scripts.score_ragas_s11`` cheap and keeps the
  pytest suite free of the scoring stack.

Usage::

    uv run python scripts/score_ragas_s11.py var/s11_samples.json
    uv run python scripts/score_ragas_s11.py var/s11_samples.json --out var/s11_ragas.json
    uv run python scripts/score_ragas_s11.py var/s11_samples.json --judge-model gpt-4o-mini

Prerequisites: ``ragas`` and ``datasets`` from the project's dev dependency group
(spec 019), and ``OPENAI_API_KEY`` for the judge and the embeddings. A single judge
run is **one sample**; treat the numbers as a baseline, not a measurement of truth,
and never hand-adjust them.
"""

from __future__ import annotations

import argparse
import importlib
import json
import statistics
import sys
import types
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # runnable as a file as well as a module.
    sys.path.insert(0, str(ROOT))

#: The four metrics, in the order they are printed and scored. Also the header
#: cells of the markdown table, so a reader of the report and a reader of the JSON
#: cannot see different names.
METRIC_NAMES: list[str] = [
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall",
]

#: Label of the averaged row. The double asterisks are part of the contract: the
#: table is pasted into ``session11_report.md`` and the bold row must stay bold.
AVERAGE_LABEL = "**average**"

#: Module ragas imports at load time that langchain-community 0.4.x stopped shipping.
VERTEX_MODULE = "langchain_community.chat_models.vertexai"

#: Default judge. Cheap on purpose: four metrics over five samples is ~20 judged
#: calls, and the baseline must be affordable to re-run after every prompt change.
DEFAULT_JUDGE_MODEL = "gpt-4o-mini"

#: Default embedding model for ``answer_relevancy``. Same model the corpus uses,
#: so a metric is never quietly measuring a second embedding space.
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"


# --- the vertexai shim ------------------------------------------------------


class _Unavailable:
    """Stub for a class ragas imports but never needs at runtime.

    It raises on *instantiation*, not on import, which is what makes it honest: a
    caller that only imports the symbol (ragas does) proceeds, and a caller that
    actually asks for a Vertex model gets a clear error instead of a silent ``None``.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError(
            "Vertex AI is not available: langchain-community no longer ships "
            f"{VERTEX_MODULE}. This stub exists only so ragas can import; "
            "configure an OpenAI-compatible judge model instead."
        )


class _StubModule(types.ModuleType):
    """A module-shaped stub whose unknown attributes are the raising class.

    Anything ragas reaches for by name resolves to :class:`_Unavailable`, so an
    unanticipated import cannot become a silent ``None``. Dunder lookups still
    raise ``AttributeError``, because the import machinery probes names such as
    ``__path__`` and ``__all__`` and must see a normal missing attribute.
    """

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return _Unavailable


def _install_vertex_shim() -> None:
    """Make ``langchain_community.chat_models.vertexai`` importable if it is missing.

    Behaviour, in order:

    * ``langchain_community`` absent — nothing to patch, return (the caller then
      fails later on the real missing dependency, which is the honest error).
    * a real module already importable — leave it strictly alone.
    * the stub already registered — do nothing, so calling twice is safe.

    Idempotency is not decoration: :func:`score_samples` calls this
    unconditionally before importing ragas, and a second call in the same process
    (two runs, a test, a notebook) must not replace a module ragas already holds a
    reference to.
    """
    try:
        importlib.import_module("langchain_community")
    except Exception:  # noqa: BLE001 - not installed, or not importable: no patch.
        return

    # Already resolved in this process (a real module or a previous stub): leave it.
    if VERTEX_MODULE not in sys.modules:
        try:
            # A real module that merely has not been imported yet stays untouched.
            importlib.import_module(VERTEX_MODULE)
        except Exception:  # noqa: BLE001 - missing: register the stub instead.
            stub = _StubModule(VERTEX_MODULE)
            stub.__doc__ = (
                "Stub registered by scripts/score_ragas_s11.py: "
                "langchain-community no longer ships this module and ragas "
                "imports it at load time."
            )
            # Explicit names first, so the common imports are obvious on inspection;
            # ``_StubModule.__getattr__`` covers anything else ragas asks for.
            stub.ChatVertexAI = _Unavailable
            stub.VertexAIChat = _Unavailable
            stub._Unavailable = _Unavailable
            sys.modules[VERTEX_MODULE] = stub
            # The parent package needs the attribute too: attribute access and a
            # ``from ... import vertexai`` both resolve through it.
            try:
                chat_models = importlib.import_module("langchain_community.chat_models")
                setattr(chat_models, "vertexai", stub)
            except Exception:  # noqa: BLE001 - attaching to the parent is best effort.
                pass

    _ensure_llms_vertex()


def _ensure_llms_vertex() -> None:
    """``langchain_community.llms.VertexAI`` must exist as an attribute.

    Some ragas/langchain paths reach for the LLM class directly instead of the chat
    model. The attribute is added only when absent, so a real class is never
    replaced.
    """
    try:
        llms = importlib.import_module("langchain_community.llms")
    except Exception:  # noqa: BLE001 - nothing to patch.
        return
    if not hasattr(llms, "VertexAI"):
        llms.VertexAI = _Unavailable  # type: ignore[attr-defined]


# --- pure table renderer ----------------------------------------------------


def _metric_value(row: dict, metric: str) -> float:
    """One metric as a float; a missing/NaN cell renders as 0.000 rather than "nan"."""
    value = row.get(metric)
    if value is None:
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if number == number else 0.0  # NaN -> 0.0


def markdown_table(ids: list[str], rows: list[dict]) -> str:
    """Render the scores as a markdown table, one row per id, average last.

    The header cells are the four metric names verbatim, so the table can be
    pasted into ``session11_report.md`` and diffed. Every metric is formatted to
    three decimals: more digits would suggest a precision a single judge run does
    not have, fewer would hide the differences this baseline exists to show.

    Args:
        ids: Row labels, in output order (``["Q1", ..., "Q5"]``).
        rows: One dict per sample, each with ``id`` and the four metric keys.

    Returns:
        A markdown table; the last row's first cell is exactly ``**average**``.
    """
    by_id = {row.get("id"): row for row in rows}

    lines = [
        "| query | " + " | ".join(METRIC_NAMES) + " |",
        "| --- | " + " | ".join("---" for _ in METRIC_NAMES) + " |",
    ]

    for sample_id in ids:
        row = by_id.get(sample_id) or {}
        cells = " | ".join(f"{_metric_value(row, metric):.3f}" for metric in METRIC_NAMES)
        lines.append(f"| {sample_id} | {cells} |")

    # Average over the samples actually scored, in the order they were requested.
    scored = [by_id[sample_id] for sample_id in ids if sample_id in by_id]
    averages: list[str] = []
    for metric in METRIC_NAMES:
        values = [_metric_value(row, metric) for row in scored]
        mean = statistics.fmean(values) if values else 0.0
        averages.append(f"{mean:.3f}")
    lines.append(f"| {AVERAGE_LABEL} | " + " | ".join(averages) + " |")

    return "\n".join(lines)


# --- samples ----------------------------------------------------------------


def load_samples(path: Path) -> list[dict]:
    """Read the collector's JSON output and fail loudly on a malformed sample."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        raise SystemExit(f"{path} must contain a non-empty JSON list of samples")
    required = ("id", "question", "answer", "contexts", "ground_truth")
    for sample in payload:
        missing = [key for key in required if key not in sample]
        if missing:
            raise SystemExit(f"{path}: sample {sample.get('id', '?')} is missing {missing}")
    return payload


def _judge_llm(judge_model: str) -> Any:
    """Wrap an OpenAI-compatible chat model for ragas.

    Imported here (not at module level) so this module stays importable without
    the scoring stack, exactly like the ragas import itself.
    """
    from langchain_openai import ChatOpenAI
    from ragas.llms import LangchainLLMWrapper

    return LangchainLLMWrapper(ChatOpenAI(model=judge_model, temperature=0))


def _judge_embeddings(embedding_model: str) -> Any:
    """Wrap OpenAI embeddings for ``answer_relevancy``."""
    from langchain_openai import OpenAIEmbeddings
    from ragas.embeddings import LangchainEmbeddingsWrapper

    return LangchainEmbeddingsWrapper(OpenAIEmbeddings(model=embedding_model))


def _metric_objects() -> list[Any]:
    """The four metric objects ragas should evaluate.

    Looked up by name from ``ragas.metrics`` at call time rather than imported at
    module level, because the metric singletons moved between ragas versions and a
    hard import would pin this script to one of them. A missing metric is a hard
    error: silently scoring three of four metrics would produce a table that lies
    by omission.
    """
    from ragas import metrics as ragas_metrics

    resolved: list[Any] = []
    for name in METRIC_NAMES:
        metric = getattr(ragas_metrics, name, None)
        if metric is None:
            raise SystemExit(
                f"ragas.metrics has no '{name}'. This scorer was written against "
                "ragas>=0.4; check the installed version (uv pip show ragas)."
            )
        resolved.append(metric)
    return resolved


def _ragas_dataset(samples: list[dict]) -> Any:
    """Build the ragas evaluation dataset from the collected samples.

    Column names are ragas' modern ones (``user_input``, ``response``,
    ``retrieved_contexts``, ``reference``); the collector's field names are the
    on-disk ones and never leak into the judge.
    """
    from datasets import Dataset

    return Dataset.from_dict(
        {
            "user_input": [sample["question"] for sample in samples],
            "response": [sample["answer"] for sample in samples],
            "retrieved_contexts": [list(sample["contexts"]) for sample in samples],
            "reference": [sample["ground_truth"] for sample in samples],
        }
    )


def score_samples(
    samples: list[dict],
    *,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
) -> list[dict]:
    """Score every sample and return one row per sample id.

    ``ragas`` and ``datasets`` are imported **here**, after the shim — this is the
    single place in the repository where the scoring stack is loaded, and it is
    never reached by importing this module.

    Returns:
        ``[{"id": "Q1", "faithfulness": ...}, ...]`` in sample order. A metric
        ragas could not compute is returned as ``None`` and rendered as 0.000.
    """
    _install_vertex_shim()

    from ragas import evaluate  # noqa: PLC0415 - lazy on purpose (see docstring)

    dataset = _ragas_dataset(samples)
    result = evaluate(
        dataset,
        metrics=_metric_objects(),
        llm=_judge_llm(judge_model),
        embeddings=_judge_embeddings(embedding_model),
        raise_exceptions=False,
    )

    frame = result.to_pandas()
    rows: list[dict] = []
    for index, sample in enumerate(samples):
        row: dict[str, Any] = {"id": sample["id"]}
        for metric in METRIC_NAMES:
            value = None
            if metric in frame.columns:
                raw = frame[metric].iloc[index]
                value = None if raw != raw else float(raw)  # NaN -> None
            row[metric] = value
        rows.append(row)
    return rows


# --- CLI --------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Score Session-11 generation samples with RAGAS and print the metric "
            "table. Reads the JSON list written by scripts/eval_generation_s11.py."
        )
    )
    parser.add_argument(
        "samples",
        type=Path,
        help="Path to the samples JSON list produced by eval_generation_s11.py.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        metavar="PATH",
        help="Write the scores as JSON here, plus a markdown snippet beside it.",
    )
    parser.add_argument(
        "--judge-model",
        dest="judge_model",
        default=DEFAULT_JUDGE_MODEL,
        help=f"Judge model for every LLM-based metric (default {DEFAULT_JUDGE_MODEL}).",
    )
    parser.add_argument(
        "--embedding-model",
        dest="embedding_model",
        default=DEFAULT_EMBEDDING_MODEL,
        help=(
            "Embedding model for answer_relevancy and context metrics "
            f"(default {DEFAULT_EMBEDDING_MODEL}, the corpus model)."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    samples = load_samples(args.samples)
    ids = [sample["id"] for sample in samples]
    rows = score_samples(
        samples,
        judge_model=args.judge_model,
        embedding_model=args.embedding_model,
    )

    table = markdown_table(ids, rows)
    print(table)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "judge_model": args.judge_model,
            "embedding_model": args.embedding_model,
            "samples": str(args.samples),
            "metrics": METRIC_NAMES,
            "rows": rows,
        }
        args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        markdown_path = args.out.with_suffix(".md")
        markdown_path.write_text(table + "\n", encoding="utf-8")
        print(f"\nScores written to {args.out} and {markdown_path}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
