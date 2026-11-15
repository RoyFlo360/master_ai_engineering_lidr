"""Contract tests for the Session-11 golden *generation* set.

``evals/golden_generation_s11.json`` extends the Session-10 retrieval set
(``evals/golden_retrieval.json``) with a transcript and a reference answer per
query, so the RAGAS baseline and the retrieval baseline cannot drift apart.

What this file pins, one test per acceptance criterion:

* exactly five items, ``Q1``..``Q5``;
* ``query`` and ``relevant_budget_ids`` are the retrieval set's, unchanged;
* every referenced budget exists in the declared corpus;
* every component id quoted in ``ground_truth`` exists in one of that item's
  relevant budgets (a reference answer may not invent an id);
* every transcript clears the route's minimum length;
* the file declares the corpus it was graded against.

Hermetic: two JSON files and the corpus are read; nothing is executed and no
network is touched.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.generation.rag.schemas import MIN_TRANSCRIPT_CHARS

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PATH = REPO_ROOT / "evals" / "golden_generation_s11.json"
RETRIEVAL_PATH = REPO_ROOT / "evals" / "golden_retrieval.json"
CORPUS_PATH = REPO_ROOT / "data" / "budgets_sample.json"

#: The brief's component-id shape: ``[A-Z]+-\d{3}`` (``AUTH-001``, ``TXN-003``).
#:
#: Two deliberate refinements, both documented because they change what counts:
#:
#: * The lookarounds are load-bearing. The bare pattern matches ``BUD-202`` inside
#:   the budget id ``BUD-2024-001`` (``\d{3}`` stops at the third digit), which
#:   would report a component id that no budget contains. Anchoring the match away
#:   from adjacent letters/digits/hyphens refuses to read a budget id as a
#:   component id.
#: * The prefix accepts embedded digits (``[A-Z][A-Z0-9]*``) so corpus ids such as
#:   ``PSD2-002`` are covered too. This is a strict superset of the brief's shape,
#:   so every id the brief would check is still checked, and the reference answer
#:   cannot hide an invented id behind a digit in its prefix.
COMPONENT_ID = re.compile(r"(?<![A-Za-z0-9-])[A-Z][A-Z0-9]*-\d{3}(?!\d)")

EXPECTED_IDS = [f"Q{i}" for i in range(1, 6)]
REQUIRED_FIELDS = ("id", "query", "transcript", "relevant_budget_ids", "ground_truth", "note")


def load_json(path: Path) -> dict:
    assert path.exists(), f"{path} does not exist yet"
    return json.loads(path.read_text(encoding="utf-8"))


def items_of(payload: dict) -> list[dict]:
    """The item list, under whichever conventional key the file uses.

    ``golden_retrieval.json`` nests its items under ``queries``; the contract
    fixes the item fields, not the collection key, so either of the two obvious
    names is accepted instead of pinning an arbitrary choice.
    """
    for key in ("queries", "items"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    pytest.fail(
        "golden_generation_s11.json must nest its items under 'queries' or "
        f"'items'; found keys {sorted(payload)}"
    )


@pytest.fixture(scope="module")
def golden() -> dict:
    return load_json(GOLDEN_PATH)


@pytest.fixture(scope="module")
def golden_items(golden: dict) -> list[dict]:
    return items_of(golden)


@pytest.fixture(scope="module")
def retrieval_by_id() -> dict[str, dict]:
    payload = load_json(RETRIEVAL_PATH)
    return {item["id"]: item for item in payload["queries"]}


@pytest.fixture(scope="module")
def corpus() -> dict:
    """Budget id -> {component ids}, plus the raw list for existence checks."""
    budgets = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    return {
        budget["budget_id"]: {
            component["component_id"] for component in budget.get("components") or []
        }
        for budget in budgets
    }


# --- shape ------------------------------------------------------------------


def test_the_file_declares_the_corpus_it_is_graded_against(golden: dict) -> None:
    assert golden.get("corpus") == "data/budgets_sample.json"


def test_exactly_five_items_with_the_expected_ids(golden_items: list[dict]) -> None:
    ids = [item.get("id") for item in golden_items]

    assert len(golden_items) == 5, ids
    assert ids == EXPECTED_IDS, ids


def test_every_item_has_the_contract_fields(golden_items: list[dict]) -> None:
    for item in golden_items:
        missing = [field for field in REQUIRED_FIELDS if field not in item]
        assert not missing, (item.get("id"), missing)
        assert isinstance(item["relevant_budget_ids"], list) and item["relevant_budget_ids"]
        assert isinstance(item["ground_truth"], str) and item["ground_truth"].strip()
        assert isinstance(item["note"], str) and item["note"].strip()


# --- fidelity to the retrieval golden set -----------------------------------


def test_the_query_and_labels_match_the_retrieval_set(
    golden_items: list[dict], retrieval_by_id: dict[str, dict]
) -> None:
    for item in golden_items:
        retrieval = retrieval_by_id.get(item["id"])
        assert retrieval is not None, f"{item['id']} has no retrieval counterpart"
        assert item["query"] == retrieval["query"], item["id"]
        assert item["relevant_budget_ids"] == retrieval["relevant_budget_ids"], item["id"]


# --- corpus-derived ground truth --------------------------------------------


def test_every_relevant_budget_exists_in_the_corpus(
    golden_items: list[dict], corpus: dict
) -> None:
    for item in golden_items:
        unknown = [
            budget_id
            for budget_id in item["relevant_budget_ids"]
            if budget_id not in corpus
        ]
        assert not unknown, (item["id"], unknown)


def test_every_component_id_in_the_ground_truth_exists_in_a_relevant_budget(
    golden_items: list[dict], corpus: dict
) -> None:
    for item in golden_items:
        allowed: set[str] = set()
        for budget_id in item["relevant_budget_ids"]:
            allowed |= corpus.get(budget_id, set())
        quoted = set(COMPONENT_ID.findall(item["ground_truth"]))
        unknown = sorted(quoted - allowed)
        assert not unknown, (
            f"{item['id']} quotes component ids absent from its relevant budgets: "
            f"{unknown} (allowed: {sorted(allowed)})"
        )


def test_every_transcript_clears_the_route_minimum(golden_items: list[dict]) -> None:
    for item in golden_items:
        transcript = item["transcript"]
        assert isinstance(transcript, str), item["id"]
        assert len(transcript) >= MIN_TRANSCRIPT_CHARS, (
            item["id"],
            len(transcript),
            MIN_TRANSCRIPT_CHARS,
        )
