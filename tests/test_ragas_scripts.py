"""Contract tests for the Session-11 RAGAS collector and scorer scripts.

Two scripts, two different hazards:

* ``scripts/eval_generation_s11.py`` **collects** samples by running the real
  pipeline. Its pure halves — ``render_estimate_text`` and ``build_sample`` — are
  tested from fakes, and its import must stay provider-free and network-free so
  it can run in the project venv (which does not install ``ragas``).
* ``scripts/score_ragas_s11.py`` **scores** them. ``ragas`` is heavy, imports a
  ``langchain_community`` module that 0.4.x does not ship, and must therefore be
  imported lazily, after the vertexai shim. The table renderer is pure.

Everything here is hermetic: fakes, ``subprocess`` import checks and a pure
string renderer. No network, no provider, no ragas execution.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.generation.rag.schemas import GroundedEstimate

REPO_ROOT = Path(__file__).resolve().parents[1]
STREAM_SOURCE = REPO_ROOT / "scripts" / "eval_generation_s11.py"
SCORER_SOURCE = REPO_ROOT / "scripts" / "score_ragas_s11.py"

COLLECTOR = "scripts.eval_generation_s11"
SCORER = "scripts.score_ragas_s11"

METRICS = ("faithfulness", "answer_relevancy", "context_precision", "context_recall")


# --- import helpers ---------------------------------------------------------


def _module(name: str):
    """Import ``name``, failing with a readable message when the file is absent."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name or name.startswith(f"{exc.name}."):
            pytest.fail(f"{name} does not exist yet ({exc})")
        raise


def collector():
    return _module(COLLECTOR)


def scorer():
    return _module(SCORER)


def _run_python(*args: str, code: str | None = None) -> subprocess.CompletedProcess:
    """Run this interpreter in the repo root with API keys removed from the env."""
    env = {key: value for key, value in os.environ.items() if not key.endswith("_API_KEY")}
    argv = [sys.executable, *(["-c", code] if code is not None else args)]
    return subprocess.run(
        argv,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )


# --- shared fixtures --------------------------------------------------------


def estimate_payload(*, grounded: bool = True) -> dict:
    """One grounded task and, when asked, one unsupported task."""
    tasks = [
        {
            "name": "OAuth 2.0 flow",
            "estimated_hours": 160,
            "rationale": "The retrieved authentication budget records 120 h plus 40 h.",
            "grounded": True,
            "sources": [
                {
                    "chunk_id": 1,
                    "document_id": 10,
                    "evidence": "The authentication module took 120 hours.",
                }
            ],
        }
    ]
    if not grounded:
        tasks.append(
            {
                "name": "PKCE device flow",
                "estimated_hours": None,
                "rationale": "No retrieved budget covers device-code PKCE.",
                "grounded": False,
                "sources": [],
            }
        )
    return {
        "summary": "Authentication backend, 160 hours.",
        "modules": [
            {"name": "Authentication", "tasks": tasks, "estimated_hours": 160}
        ],
        "total_hours": 160,
        "citations": [
            {
                "chunk_id": 1,
                "budget_id": "BUD-2024-001",
                "claim": "Supports the authentication estimate.",
            }
        ],
        "confidence_pct": 74,
        "grounded": True,
    }


def sample_estimate(*, grounded: bool = True) -> GroundedEstimate:
    return GroundedEstimate.model_validate(estimate_payload(grounded=grounded))


class FakeReport:
    """Duck-typed ``CitationReport``: ``build_sample`` only has to serialise it."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def model_dump(self, **kwargs) -> dict:
        return dict(self.payload)

    def model_dump_json(self, **kwargs) -> str:
        return json.dumps(self.payload)


def citation_report_payload() -> dict:
    return {
        "total_lines": 2,
        "grounded_lines": 1,
        "dangling_lines": 0,
        "insufficient_lines": 1,
        "verified_citations": 1,
        "dangling_citations": [],
        "lines": [
            {
                "module": "Authentication",
                "component": "OAuth 2.0 flow",
                "status": "grounded",
                "cited_chunk_ids": [1],
                "dangling_chunk_ids": [],
            },
            {
                "module": "Authentication",
                "component": "PKCE device flow",
                "status": "insufficient",
                "cited_chunk_ids": [],
                "dangling_chunk_ids": [],
            },
        ],
    }


def make_report():
    """A real ``CitationReport`` when the contract is implemented, else a fake."""
    payload = citation_report_payload()
    try:
        from app.generation.rag.validation import CitationReport
    except ImportError:
        return FakeReport(payload)
    return CitationReport.model_validate(payload)


def chunk(chunk_id: int, content: str):
    from app.generation.rag.retrieval.schemas import RetrievedChunk

    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=10,
        budget_id="BUD-2024-001",
        component_id="AUTH-001",
        chunk_type="budget_component",
        content=content,
        sector="finance",
        project_year=2024,
        distance=0.1,
        source="vector",
    )


# --- collector: GOLDEN_PATH -------------------------------------------------


def test_the_golden_path_is_a_module_constant_pointing_at_the_s11_file() -> None:
    module = collector()

    assert hasattr(module, "GOLDEN_PATH"), "eval_generation_s11 must define GOLDEN_PATH"
    path = Path(module.GOLDEN_PATH)
    assert path.name == "golden_generation_s11.json", path
    assert path.parent.name == "evals", path
    assert path.resolve() == (REPO_ROOT / "evals" / "golden_generation_s11.json")
    assert path.exists(), f"{path} has not been written yet"


# --- collector: pure renderer ----------------------------------------------


def test_render_estimate_text_shows_the_totals_the_modules_and_the_tasks() -> None:
    module = collector()
    text = module.render_estimate_text(sample_estimate())

    assert "160" in text, text
    assert "74" in text, text
    assert "Authentication" in text
    assert "OAuth 2.0 flow" in text


def test_render_estimate_text_marks_each_task_and_carries_its_rationale() -> None:
    module = collector()
    text = module.render_estimate_text(sample_estimate(grounded=False))
    lowered = text.lower()

    # Per-task grounded tag, whatever wording the collector chooses.
    assert "grounded" in lowered
    assert any(
        marker in lowered
        for marker in ("insufficient", "ungrounded", "not grounded", "no evidence")
    ), text
    # The only free-text "assumption" the schema carries is the task rationale.
    assert "No retrieved budget covers device-code PKCE." in text
    assert "The retrieved authentication budget records 120 h plus 40 h." in text


def test_render_estimate_text_is_deterministic() -> None:
    module = collector()
    estimate = sample_estimate()

    assert module.render_estimate_text(estimate) == module.render_estimate_text(estimate)


# --- collector: pure sample builder ----------------------------------------


def test_build_sample_returns_the_ragas_keys_and_values() -> None:
    module = collector()
    estimate = sample_estimate()
    chunks = [chunk(1, "The authentication module took 120 hours."), chunk(2, "Token rotation added 40 hours.")]
    item = {
        "id": "Q1",
        "query": "Mobile banking application with OAuth2 authentication.",
        "ground_truth": "An authentication backend of about 160 hours.",
    }

    sample = module.build_sample(
        item, estimate=estimate, chunks=chunks, citation_report=make_report()
    )

    assert set(sample) == {
        "question",
        "answer",
        "contexts",
        "ground_truth",
        "citation_report",
        "id",
    }
    assert sample["id"] == "Q1"
    assert sample["question"] == item["query"]
    assert sample["ground_truth"] == item["ground_truth"]
    assert sample["contexts"] == [chunk_.content for chunk_ in chunks]
    assert sample["answer"] == module.render_estimate_text(estimate)
    assert sample["answer"]
    assert isinstance(sample["citation_report"], dict)
    assert sample["citation_report"]["total_lines"] == 2
    assert sample["citation_report"]["dangling_citations"] == []


# --- collector: import surface ---------------------------------------------


def test_importing_the_collector_needs_no_network_or_provider() -> None:
    result = _run_python(code=f"import {COLLECTOR}")

    assert result.returncode == 0, result.stderr


def test_the_collector_cli_documents_collect_only_and_limit() -> None:
    assert STREAM_SOURCE.exists(), f"{STREAM_SOURCE} does not exist yet"
    result = _run_python(str(STREAM_SOURCE), "--help")

    assert result.returncode == 0, result.stderr
    assert "--collect-only" in result.stdout, result.stdout
    assert "--limit" in result.stdout, result.stdout


# --- scorer: pure markdown table -------------------------------------------


def _table_rows(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= set("-: ") for cell in cells):
            continue  # the markdown separator row
        rows.append(cells)
    return rows


def _id_column(rows: list[list[str]], *labels: str) -> int:
    """The column that holds the row labels (``Q1``, ``**average**``).

    Looked up rather than assumed: the contract fixes the table's *content* (one
    row per id, then an average row over the four metrics), not which column
    comes first.
    """
    for index in range(len(rows[0])):
        column = {row[index] for row in rows if index < len(row)}
        if all(label in column for label in labels):
            return index
    raise AssertionError(f"no column holds {labels}; table was {rows}")


def test_markdown_table_has_one_row_per_id_and_a_final_average_row() -> None:
    module = scorer()
    ids = ["Q1", "Q2"]
    rows = [
        {
            "id": "Q1",
            "faithfulness": 1.0,
            "answer_relevancy": 0.6,
            "context_precision": 0.3,
            "context_recall": 0.2,
        },
        {
            "id": "Q2",
            "faithfulness": 0.5,
            "answer_relevancy": 0.4,
            "context_precision": 0.1,
            "context_recall": 0.0,
        },
    ]

    table = module.markdown_table(ids, rows)

    parsed = _table_rows(table)
    assert len(parsed) >= 2, table
    header, *body = parsed
    header_by_metric = {name: header.index(name) for name in METRICS}
    id_column = _id_column(body, *ids, "**average**")

    data_rows = [row for row in body if row[id_column] in ids]
    assert [row[id_column] for row in data_rows] == ids
    average_rows = [row for row in body if row[id_column] == "**average**"]
    assert len(average_rows) == 1, parsed
    assert parsed.index(average_rows[0]) == len(parsed) - 1, "average must be last"

    averages = {
        "faithfulness": (1.0 + 0.5) / 2,
        "answer_relevancy": (0.6 + 0.4) / 2,
        "context_precision": (0.3 + 0.1) / 2,
        "context_recall": (0.2 + 0.0) / 2,
    }
    for metric, expected in averages.items():
        assert average_rows[0][header_by_metric[metric]] == f"{expected:.3f}"


def test_markdown_table_formats_every_metric_to_three_decimals() -> None:
    module = scorer()
    ids = ["Q1"]
    rows = [
        {
            "id": "Q1",
            "faithfulness": 1.0,
            "answer_relevancy": 0.6,
            "context_precision": 0.3,
            "context_recall": 0.25,
        }
    ]

    parsed = _table_rows(module.markdown_table(ids, rows))
    header, *body = parsed
    id_column = _id_column(body, "Q1")
    row = next(item for item in body if item[id_column] == "Q1")

    for metric in METRICS:
        value = row[header.index(metric)]
        assert value == f"{rows[0][metric]:.3f}", (metric, value)


# --- scorer: the vertexai shim and the lazy ragas import --------------------


def test_the_vertex_shim_is_idempotent() -> None:
    module = scorer()

    assert hasattr(module, "_install_vertex_shim")
    if importlib.util.find_spec("langchain_community") is None:
        pytest.skip("langchain_community is not installed; the shim has nothing to patch")
    module._install_vertex_shim()
    # A second call must not raise: the scorer runs it unconditionally.
    module._install_vertex_shim()

    # After the shim, the module ragas imports on load is importable.
    importlib.import_module("langchain_community.chat_models.vertexai")


def test_importing_the_scorer_does_not_import_ragas() -> None:
    assert SCORER_SOURCE.exists(), f"{SCORER_SOURCE} does not exist yet"
    code = (
        "import sys; "
        f"import {SCORER}; "
        "loaded = sorted(m for m in sys.modules if m == 'ragas' or m.startswith('ragas.')); "
        "print('ragas imported at import time:', loaded); "
        "sys.exit(0 if not loaded else 1)"
    )

    result = _run_python(code=code)

    assert result.returncode == 0, (
        "importing the scorer must not import ragas (import it inside the scoring "
        f"function): {result.stderr or result.stdout}"
    )
