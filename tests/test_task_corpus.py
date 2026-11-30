"""The Session-13 task corpus generator (``scripts/build_task_corpus.py``).

The corpus is the evidence ``task_hours`` searches; if it does not validate as our
``Budget`` schema, or if the structural chunker drops a task, the whole per-task
hours path is grounded on nothing. These tests pin determinism, schema validity,
the chunk type wiring and the chunk count — hermetically, no network, no DB.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.schemas import Budget
from app.embedding_pipeline.store.repository import HISTORICAL_TASK, chunk_type_for_document_type

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "build_task_corpus.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_task_corpus", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generation_is_deterministic_for_a_seed() -> None:
    module = _load()
    assert module.generate_corpus(seed=7, budgets=5) == module.generate_corpus(seed=7, budgets=5)


def test_a_different_seed_changes_the_corpus() -> None:
    module = _load()
    assert module.generate_corpus(seed=7, budgets=5) != module.generate_corpus(seed=8, budgets=5)


def test_every_generated_budget_validates_against_the_schema() -> None:
    module = _load()
    for budget in module.generate_corpus(seed=7, budgets=6):
        Budget.model_validate(budget)  # raises on any invalid row


def test_every_component_records_hours_and_names_its_module() -> None:
    module = _load()
    for budget in module.generate_corpus(seed=7, budgets=6):
        for component in budget["components"]:
            assert component["estimated_hours"] > 0
            # The description names the module, which is what makes the task
            # search text and the chunk vocabulary line up.
            assert "module" in component["description"]


def test_generated_corpus_chunks_to_one_historical_task_per_task() -> None:
    module = _load()
    budgets = [Budget.model_validate(b) for b in module.generate_corpus(seed=7, budgets=4)]
    total_tasks = sum(len(b.components) for b in budgets)
    chunks = JSONStructuralChunker().chunk(budgets)
    assert len(chunks) == total_tasks
    # Every chunk carries the hours the consensus reads.
    assert all("estimated_hours" in chunk.metadata for chunk in chunks)


def test_document_type_maps_to_the_historical_task_chunk_type() -> None:
    assert chunk_type_for_document_type("historical_task_breakdown") == HISTORICAL_TASK
    assert chunk_type_for_document_type("budget") == "budget_component"


def test_generate_only_writes_the_file(tmp_path) -> None:
    module = _load()
    out = tmp_path / "task_corpus.json"
    assert module.main(["--generate-only", "--out", str(out), "--budgets", "3"]) == 0
    assert out.is_file()
    import json

    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["chunk_type"] == HISTORICAL_TASK
    assert len(payload["budgets"]) == 3
