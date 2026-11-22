"""Unit tests for context augmentation (Session 12).

Augmentation runs *before* the assembly, so it must preserve every id the
citation machinery depends on. These tests pin that, plus the edge-loading order
and the purity of the passes.
"""

from __future__ import annotations

import pytest

from app.generation.rag.context_assembler import sources_of
from app.generation.rag.quality.augmentation import (
    KEY_POINT_CHARS,
    KEY_POINT_SENTENCES,
    augment_chunks,
    compress_chunk,
    extract_key_points,
    reorder_edge_loaded,
)
from app.generation.rag.retrieval.schemas import RetrievedChunk


def chunk(chunk_id: int, content: str = "Sentence one. Sentence two. Sentence three.") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=chunk_id * 10,
        chunk_type="budget_component",
        content=content,
        distance=0.1 * chunk_id,
        source="vector",
    )


def ranked(n: int) -> list[RetrievedChunk]:
    return [chunk(i) for i in range(1, n + 1)]


# --- extract_key_points ----------------------------------------------------


def test_extract_key_points_returns_the_leading_sentences() -> None:
    text = extract_key_points(chunk(1))

    assert text.startswith("Sentence one.")
    assert KEY_POINT_SENTENCES == 2
    assert "Sentence three" not in text


def test_extract_key_points_never_exceeds_the_character_cap() -> None:
    long = chunk(1, content=" ".join(["word"] * 500))

    assert len(extract_key_points(long)) <= KEY_POINT_CHARS + 1  # +1 for the ellipsis


def test_extract_key_points_of_an_empty_chunk_is_empty() -> None:
    assert extract_key_points(chunk(1, content="")) == ""


# --- compress_chunk --------------------------------------------------------


def test_compress_chunk_preserves_every_identifying_field() -> None:
    original = chunk(7)
    compressed = compress_chunk(original)

    assert compressed.chunk_id == original.chunk_id
    assert compressed.document_id == original.document_id
    assert compressed.distance == original.distance
    assert compressed.source == original.source


def test_compress_chunk_only_shortens_the_content() -> None:
    original = chunk(7, content="A. B. C. D. E.")

    assert len(compress_chunk(original).content) <= len(original.content)


def test_compress_chunk_leaves_a_short_chunk_untouched() -> None:
    original = chunk(7, content="Only one sentence.")

    assert compress_chunk(original).content == original.content


# --- reorder_edge_loaded ---------------------------------------------------


def test_reorder_preserves_the_id_set() -> None:
    chunks = ranked(5)

    assert {c.chunk_id for c in reorder_edge_loaded(chunks)} == {1, 2, 3, 4, 5}


def test_reorder_puts_the_best_chunk_first_and_the_second_best_last() -> None:
    ordered = reorder_edge_loaded(ranked(5))

    assert ordered[0].chunk_id == 1
    assert ordered[-1].chunk_id == 2


def test_reorder_does_not_mutate_the_input_list() -> None:
    chunks = ranked(5)
    before = [c.chunk_id for c in chunks]

    reorder_edge_loaded(chunks)

    assert [c.chunk_id for c in chunks] == before


@pytest.mark.parametrize("n", [0, 1, 2])
def test_reorder_leaves_fewer_than_three_chunks_in_order(n: int) -> None:
    chunks = ranked(n)

    assert [c.chunk_id for c in reorder_edge_loaded(chunks)] == [c.chunk_id for c in chunks]


# --- augment_chunks --------------------------------------------------------


def test_augment_with_both_flags_off_is_the_identity() -> None:
    chunks = ranked(4)

    assert augment_chunks(chunks, compress=False, reorder=False) == chunks


def test_augment_preserves_the_id_set() -> None:
    chunks = ranked(6)

    assert {c.chunk_id for c in augment_chunks(chunks)} == {c.chunk_id for c in chunks}


def test_augment_never_changes_the_inclusion_decision() -> None:
    """``sources_of`` is the citation gate; augmentation must not perturb it."""
    chunks = ranked(5)

    assert sources_of(augment_chunks(chunks)) == sources_of(chunks)
