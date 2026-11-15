"""Contract tests for the Session-11 grounded-estimation prompt templates (QA-1).

The schema can reject an inconsistent *answer*, but only the prompt can stop the
model from producing one. Session 11 therefore rewrites
``app/prompts/rag_grounded_estimation/v1/{system,user}.j2`` so that:

* every line carries ``grounded`` true/false;
* every source carries ``chunk_id``, ``document_id`` and a **verbatim**
  ``evidence`` span (not a paraphrase);
* an ungrounded line carries no hours — it names what is missing instead;
* only ids that literally appear in ``<sources>`` may be cited;
* the corrective retry names the offending ids and repeats the per-line rule.

These tests read the template *files* as text. No LLM is called and nothing is
rendered with model data: the assertion is about the instruction the model will
receive, not about one interpolated answer. Assertions check concepts (keywords
and the clause that carries them), not exact sentences, so the prompt can be
reworded without churn.
"""

from __future__ import annotations

import re
from pathlib import Path

_PROMPT_DIR = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "prompts"
    / "rag_grounded_estimation"
    / "v1"
)

#: Phrasings that introduce the ungrounded rule, most specific first. The clause
#: around the first match is what the no-hours assertion is scoped to.
_UNGROUNDED_HINTS = (
    "grounded: false",
    "grounded=false",
    "grounded = false",
    "grounded is false",
    "grounded to false",
    "not grounded",
    "ungrounded",
)


def system_text() -> str:
    return (_PROMPT_DIR / "system.j2").read_text(encoding="utf-8")


def user_text() -> str:
    return (_PROMPT_DIR / "user.j2").read_text(encoding="utf-8")


def system_lowered() -> str:
    return system_text().lower()


def user_lowered() -> str:
    return user_text().lower()


def ungrounded_clause(lowered: str) -> str:
    """The text around the ungrounded rule, so assertions stay scoped to it."""
    for hint in _UNGROUNDED_HINTS:
        index = lowered.find(hint)
        if index != -1:
            return lowered[max(0, index - 120) : index + len(hint) + 320]
    raise AssertionError(
        "the system prompt never states the ungrounded rule "
        f"(looked for any of {_UNGROUNDED_HINTS})"
    )


# --- system.j2: per-line grounded flag and its sources ---------------------


def test_the_system_prompt_defines_grounded_as_a_per_line_flag() -> None:
    lowered = system_lowered()

    assert "grounded" in lowered
    assert "true" in lowered
    assert "false" in lowered


def test_the_system_prompt_requires_a_sources_entry_per_line() -> None:
    lowered = system_lowered()

    # The per-line `sources` list is new in Session 11: the template must name the
    # field *and* the document id it carries, not just the `<sources>` block.
    assert "sources" in lowered
    assert "chunk_id" in lowered
    assert "document_id" in lowered


def test_the_system_prompt_requires_a_verbatim_evidence_span() -> None:
    lowered = system_lowered()

    assert "evidence" in lowered
    # The word the model needs: quote the source, do not paraphrase it.
    assert "verbatim" in lowered


# --- system.j2: the ungrounded rule ---------------------------------------


def test_an_ungrounded_line_must_not_carry_hours() -> None:
    clause = ungrounded_clause(system_lowered())

    assert "null" in clause or ("do not" in clause and "hours" in clause)


# --- system.j2: citation provenance ---------------------------------------


def test_only_ids_present_in_the_sources_block_may_be_cited() -> None:
    lowered = system_lowered()

    assert "<sources>" in lowered
    assert re.search(r"\b(only|never)\b[^.]{0,200}\bcit", lowered)
    # The rule the schema enforces: the ids a line may cite are the chunk id and
    # the document id carried by the block, so both must be named next to it.
    assert "document_id" in lowered


# --- user.j2: the corrective retry ---------------------------------------


def test_the_retry_block_names_the_offending_chunk_ids() -> None:
    lowered = user_lowered()

    assert "<validation_feedback>" in lowered
    assert "invalid_citation_ids" in lowered
    # A retry that only lists ids teaches nothing; the per-line rule must travel
    # with it, so the same failure cannot repeat.
    assert "grounded" in lowered
    assert "document_id" in lowered


def test_the_retry_block_repeats_the_per_line_rule() -> None:
    lowered = user_lowered()

    assert "grounded" in lowered
    assert "document_id" in lowered
    assert "evidence" in lowered or "verbatim" in lowered
