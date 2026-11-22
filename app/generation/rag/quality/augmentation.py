"""Context augmentation: compression and edge-loading before assembly.

Session 12. Two passes, both pure and free:

* **Compression** rewrites a chunk's ``content`` down to its key points. It must
  never touch ``chunk_id``, ``document_id``, ``distance`` or ``source`` — those
  are what a citation and the returned ``chunks[]`` refer to.
* **Edge-loading** reorders the kept chunks so the strongest evidence sits first
  *and* last, which is where the model reads most reliably (lost-in-the-middle).

Why this matters: ``assemble``, ``sources_of`` and ``included_chunks`` share one
inclusion decision (gotcha 84). Augmentation runs *before* that decision and
preserves ids, so the three still agree. Compression changes what the model reads
without changing what it may cite.
"""

from __future__ import annotations

import re

from app.generation.rag.retrieval.schemas import RetrievedChunk

#: How many sentences of a source survive compression. Small enough to matter,
#: large enough that a single-sentence chunk is unchanged.
KEY_POINT_SENTENCES = 2

#: Character cap on a compressed source. A long paragraph compresses to this
#: many characters, cut on a word boundary where possible.
KEY_POINT_CHARS = 240

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def extract_key_points(chunk: RetrievedChunk) -> str:
    """The first ``KEY_POINT_SENTENCES`` sentences, capped at ``KEY_POINT_CHARS``.

    Extractive on purpose: no model call, no paraphrase, nothing to hallucinate.
    A chunk that is already short comes back unchanged.
    """
    text = " ".join(chunk.content.split())
    if not text:
        return ""
    sentences = _SENTENCE_SPLIT.split(text)
    kept = " ".join(sentences[:KEY_POINT_SENTENCES]).strip()
    if len(kept) <= KEY_POINT_CHARS:
        return kept
    cut = kept[:KEY_POINT_CHARS]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).rstrip() + "…"


def compress_chunk(chunk: RetrievedChunk) -> RetrievedChunk:
    """A copy of ``chunk`` whose ``content`` is its key points.

    Every identifying field is preserved verbatim. A compressed chunk and its
    original name the same source, so a citation to one is a citation to the other.
    """
    compressed = extract_key_points(chunk)
    if not compressed or compressed == chunk.content:
        return chunk
    return chunk.model_copy(update={"content": compressed})


def reorder_edge_loaded(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Place the top-ranked chunks at both edges of the prompt.

    Rank order is ``chunks[0]`` (best) … ``chunks[-1]`` (worst). The model reads
    the first and last sources most reliably, so the even-indexed chunks lead in
    order and the odd-indexed ones close in reverse: ``[A, C, E, D, B]`` for
    ``[A, B, C, D, E]``. The best chunk is first, the second-best is last, and the
    weakest evidence lands in the middle where it is cheapest to skim.

    Fewer than three chunks keep their order — there is no middle to protect, and
    reversing a pair would weaken the head the model reads first. The input list
    is never mutated.
    """
    ordered = list(chunks)
    if len(ordered) < 3:
        return ordered
    return ordered[0::2] + list(reversed(ordered[1::2]))


def augment_chunks(
    chunks: list[RetrievedChunk], *, compress: bool = True, reorder: bool = True
) -> list[RetrievedChunk]:
    """Run the augmentation passes over the kept chunks, preserving ids.

    Order of operations: compress first, then reorder. Compression cannot change
    rank (it keeps every id), so reordering after it sees the same list shape.
    """
    result = list(chunks)
    if compress:
        result = [compress_chunk(chunk) for chunk in result]
    if reorder:
        result = reorder_edge_loaded(result)
    return result
