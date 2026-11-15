"""Contract tests for the Session-11 source block and inclusion decision (QA-1).

``context_assembler`` is the only place that decides which retrieved chunks reach
the prompt, so it is also the only honest source for two Session-11 answers:

* **``document_id`` on every ``<source>`` block.** A per-line citation names both
  ids; if the block never carries the document id, the model can only guess it.
* **``included_chunks``.** The RAGAS ``contexts`` must be the chunks that were
  actually put in the prompt, not the retrieved list, and the citation verifier
  must agree with the same decision. ``included_chunks`` exposes that decision as
  data instead of a set of ids.

The invariants pinned here: the block shape (attribute set and order), the
escaping of attribute values, ``included_chunks`` ids == ``sources_of`` ids for
the same budget, whole-chunk truncation, and the unconditional first chunk.

Chunks are built directly (``RetrievedChunk``); no pipeline, no database.
"""

from __future__ import annotations

import inspect
import re

import pytest

from app.generation.rag import context_assembler
from app.generation.rag.context_assembler import (
    MAX_CONTEXT_TOKENS,
    approx_tokens,
    assemble,
    sources_of,
)
from app.generation.rag.retrieval.schemas import RetrievedChunk

_OPENING_TAG = re.compile(r"<source\b[^>]*>")
_DOCUMENT_ID = re.compile(r'document_id="([^"]*)"')


def make_chunk(
    chunk_id: int,
    content: str,
    *,
    document_id: int | None = None,
    sector: str = "finance",
    project_year: int = 2024,
    budget_id: str | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=100 + chunk_id if document_id is None else document_id,
        budget_id=budget_id if budget_id is not None else f"BUD-{chunk_id:03d}",
        component_id=f"CMP-{chunk_id:03d}",
        chunk_type="budget_component",
        content=content,
        sector=sector,
        project_year=project_year,
        distance=0.1 + chunk_id / 100,
        source="vector",
    )


def opening_tags(text: str) -> list[str]:
    return _OPENING_TAG.findall(text)


# --- the block carries the document id -------------------------------------


def test_a_source_block_names_the_document_id_in_the_contract_order() -> None:
    out = assemble([make_chunk(1, "Authentication module, 120 hours.")])

    assert (
        '<source id="1" document_id="101" budget="BUD-001" '
        'sector="finance" year="2024">'
    ) in out


def test_each_block_carries_its_own_document_id() -> None:
    chunks = [
        make_chunk(1, "one", document_id=501),
        make_chunk(2, "two", document_id=502),
    ]

    out = assemble(chunks)

    assert _DOCUMENT_ID.findall(out) == ["501", "502"]


def test_a_hostile_sector_still_cannot_break_the_tag() -> None:
    hostile_sector = 'Finance & "Insurance" <b>'

    out = assemble(
        [make_chunk(7, "plain payload", document_id=707, sector=hostile_sector)]
    )

    tags = opening_tags(out)
    assert len(tags) == 1
    assert 'document_id="707"' in tags[0]
    assert "&amp;" in tags[0]
    assert hostile_sector not in out


# --- included_chunks exposes the inclusion decision ------------------------


def test_included_chunks_signature_matches_the_contract() -> None:
    parameter = inspect.signature(context_assembler.included_chunks).parameters[
        "max_tokens"
    ]

    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default == MAX_CONTEXT_TOKENS


def test_included_chunks_lists_the_chunks_in_rank_order() -> None:
    chunks = [make_chunk(10, "AAA first"), make_chunk(11, "BBB second")]

    included = context_assembler.included_chunks(chunks)

    assert [chunk.chunk_id for chunk in included] == [10, 11]


@pytest.mark.parametrize("max_tokens", [MAX_CONTEXT_TOKENS, 40])
def test_included_chunks_agrees_with_sources_of(max_tokens: int) -> None:
    chunks = [
        make_chunk(1, "x" * 200),
        make_chunk(2, "y" * 200),
        make_chunk(3, "z" * 200),
    ]

    included = context_assembler.included_chunks(chunks, max_tokens=max_tokens)

    assert {chunk.chunk_id for chunk in included} == sources_of(
        chunks, max_tokens=max_tokens
    )


def test_included_chunks_is_empty_for_an_empty_retrieval() -> None:
    assert context_assembler.included_chunks([]) == []


# --- truncation stays whole-chunk -----------------------------------------


def test_assemble_still_drops_whole_chunks() -> None:
    first = make_chunk(1, "FIRST_" + "a" * 400)
    second = make_chunk(2, "SECOND_" + "b" * 20_000)
    # Budget for exactly the first block plus one token of slack.
    one_block_budget = approx_tokens(assemble([first])) + 1

    out = assemble([first, second], max_tokens=one_block_budget)

    assert first.content in out
    assert "SECOND_" not in out


def test_the_first_chunk_survives_even_when_it_alone_exceeds_the_budget() -> None:
    oversized = make_chunk(1, "OVERSIZED_" + "x" * 8_000)
    second = make_chunk(2, "SECOND_PAYLOAD")

    included = context_assembler.included_chunks(
        [oversized, second], max_tokens=1
    )
    out = assemble([oversized, second], max_tokens=1)

    assert included == [oversized]
    assert oversized.content in out
    assert second.content not in out
    assert sources_of([oversized, second], max_tokens=1) == {1}
