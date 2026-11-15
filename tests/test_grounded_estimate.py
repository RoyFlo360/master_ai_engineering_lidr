"""Unit tests for grounded generation (T0B).

Two promises are pinned here, and they are the reason this chain exists:

* **No context, no estimate.** ``generate_estimate`` must not call the model at
  all when the context is empty, and must return ``grounded=False``,
  ``modules=[]``, ``citations=[]``, ``confidence_pct=0``. A model answering from
  memory is the failure mode this whole layer was built to prevent, so the
  *call count* is asserted, not just the flags.
* **Per-line evidence survives generation.** The estimator is transport, not a
  second validator: a grounded task's ``sources`` and an ungrounded task's
  ``rationale``/``None`` hours come back exactly as the model produced them, and
  the corrective-retry channel names the dangling ids in the rendered prompt.

The estimate-level citation verifier lives in
``tests/test_rag_citations_v11.py`` (owned by the schema/verifier engineer); this
file only asserts that the estimator forwards what the verifier consumes.

The wrapper is a local fake that answers by ``response_model``. No provider, no
network, no database.
"""

from __future__ import annotations

import asyncio

import pytest

from app.generation.rag.errors import GenerationError
from app.generation.rag.estimator import build_messages, generate_estimate
from app.generation.rag.schemas import EstimationQuery, GroundedEstimate

CONTEXT = (
    "<source id=1 document_id=10 budget=BUD-2024-001 sector=finance year=2024>\n"
    "The authentication module took 120 hours across two sprints.\n"
    "<source id=2 document_id=11 budget=BUD-2024-002 sector=finance year=2024>\n"
    "Token rotation added 40 hours.\n"
)
CONTEXT_MARKER = "The authentication module took 120 hours"

USAGE = {
    "input_tokens": 300,
    "output_tokens": 120,
    "total_tokens": 420,
    "cost_usd": 0.0,
    "prompt_tokens": 300,
    "completion_tokens": 120,
}


class FakeWrapper:
    """Structured-call recorder; answers with a canned model, or raises."""

    def __init__(self, result: object | None = None, *, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict] = []

    def _answer(self, response_model):
        if self.error is not None:
            raise self.error
        result = self.result
        if response_model is None or not isinstance(response_model, type):
            return result, dict(USAGE)
        if isinstance(result, response_model):
            return result, dict(USAGE)
        try:
            return response_model.model_validate(result.model_dump()), dict(USAGE)
        except (AttributeError, ValueError):
            pass
        for name, field in response_model.model_fields.items():
            annotation = field.annotation
            if isinstance(annotation, type) and isinstance(result, annotation):
                return response_model(**{name: result}), dict(USAGE)
        raise AssertionError(
            f"fake cannot answer response_model={response_model!r} with {result!r}"
        )

    def complete_structured_chat(self, **kwargs):
        self.calls.append(kwargs)
        return self._answer(kwargs.get("response_model"))

    def complete_structured(self, **kwargs):
        self.calls.append(kwargs)
        return self._answer(kwargs.get("response_model"))


def make_query() -> EstimationQuery:
    return EstimationQuery(
        summary="OAuth 2.0 authentication backend with RBAC.",
        search_query="oauth authentication backend rbac finance",
        sector="finance",
        technologies=["python"],
        project_year=2024,
        confidence=0.8,
        source="llm",
    )


def estimate_payload(
    *,
    chunk_ids: tuple[int, ...] | list[int] = (1, 2),
    grounded: bool = True,
    confidence_pct: int = 74,
) -> dict:
    """A payload that satisfies the Session-11 per-line citation contract.

    Built as a dict (not with the schema classes) so these tests pin the
    *estimator's* behaviour: the fixture goes through ``model_validate`` exactly
    like a model response would, and a schema violation is reported here rather
    than hidden behind a constructor call.
    """
    if grounded:
        task = {
            "name": "OAuth 2.0 flow",
            "estimated_hours": 160,
            "rationale": (
                "The retrieved authentication budget records 120 h; token rotation "
                "adds 40 h."
            ),
            "grounded": True,
            "sources": [
                {
                    "chunk_id": chunk_id,
                    "document_id": 10 + chunk_id,
                    "evidence": "The authentication module took 120 hours across two sprints.",
                }
                for chunk_id in chunk_ids
            ],
        }
        module_hours = 160
        total_hours = 160
        citations = [
            {
                "chunk_id": chunk_id,
                "budget_id": f"BUD-2024-{chunk_id:03d}",
                "claim": f"Supports claim {chunk_id}.",
            }
            for chunk_id in chunk_ids
        ]
    else:
        task = {
            "name": "OAuth 2.0 flow",
            "estimated_hours": None,
            "rationale": "No retrieved budget covered PKCE refresh-token rotation.",
            "grounded": False,
            "sources": [],
        }
        module_hours = 0
        total_hours = 0
        citations = []

    return {
        "summary": "Authentication backend, 160 hours." if grounded else "No evidence.",
        # The module is kept even when the only task is unsupported: that is
        # exactly the case the per-line ``grounded`` flag exists to describe.
        "modules": [
            {
                "name": "Authentication",
                "tasks": [task],
                "estimated_hours": module_hours,
            }
        ],
        "total_hours": total_hours,
        "citations": citations,
        "confidence_pct": confidence_pct,
        "grounded": grounded,
    }


def make_estimate(
    *,
    chunk_ids: list[int] | None = None,
    grounded: bool = True,
    confidence_pct: int = 74,
) -> GroundedEstimate:
    ids = [1, 2] if chunk_ids is None else chunk_ids
    return GroundedEstimate.model_validate(
        estimate_payload(
            chunk_ids=ids, grounded=grounded, confidence_pct=confidence_pct
        )
    )


def run(coro):
    return asyncio.run(coro)


# --- generate_estimate ------------------------------------------------------


def test_a_grounded_estimate_is_passed_through() -> None:
    expected = make_estimate()
    wrapper = FakeWrapper(expected)

    result = run(
        generate_estimate(make_query(), CONTEXT, source_ids={1, 2}, wrapper=wrapper)
    )

    assert isinstance(result, GroundedEstimate)
    assert result.grounded is True
    assert result.summary == expected.summary
    assert result.total_hours == expected.total_hours
    assert [citation.chunk_id for citation in result.citations] == [1, 2]
    assert result.confidence_pct == 74
    assert len(wrapper.calls) == 1


def test_the_per_line_evidence_survives_generation() -> None:
    wrapper = FakeWrapper(make_estimate())

    result = run(
        generate_estimate(make_query(), CONTEXT, source_ids={1, 2}, wrapper=wrapper)
    )

    task = result.modules[0].tasks[0]
    assert task.grounded is True
    assert task.estimated_hours == 160
    assert [source.chunk_id for source in task.sources] == [1, 2]
    assert {source.document_id for source in task.sources} == {11, 12}
    assert task.sources[0].evidence == (
        "The authentication module took 120 hours across two sprints."
    )


def test_an_ungrounded_line_keeps_its_null_hours_and_rationale() -> None:
    wrapper = FakeWrapper(make_estimate(grounded=False, confidence_pct=0))

    result = run(
        generate_estimate(make_query(), CONTEXT, source_ids={1}, wrapper=wrapper)
    )

    task = result.modules[0].tasks[0]
    assert task.grounded is False
    assert task.estimated_hours is None
    assert task.sources == []
    assert task.rationale and "PKCE" in task.rationale
    # ``grounded`` at the estimate level is the *context* fact: the prompt did
    # carry retrieved evidence, even though this line is unsupported.
    assert result.grounded is True


def test_the_query_and_the_context_reach_the_model() -> None:
    wrapper = FakeWrapper(make_estimate())

    run(generate_estimate(make_query(), CONTEXT, source_ids={1, 2}, wrapper=wrapper))

    prompt = repr(wrapper.calls[0])
    assert CONTEXT_MARKER in prompt
    assert "oauth authentication backend rbac finance" in prompt


def test_the_corrective_retry_prompt_names_the_dangling_ids() -> None:
    """One retry, and the prompt says *which* ids to remove — not "try again"."""
    wrapper = FakeWrapper(make_estimate())

    run(
        generate_estimate(
            make_query(),
            CONTEXT,
            source_ids={1, 2},
            wrapper=wrapper,
            invalid_citation_ids=[999],
        )
    )

    user_message = wrapper.calls[0]["user_message"]
    assert "999" in user_message


def test_build_messages_renders_both_roles_without_the_retry_feedback() -> None:
    system_prompt, user_message = build_messages(make_query(), CONTEXT)

    assert "grounded" in system_prompt.lower()
    assert CONTEXT_MARKER in user_message
    assert "999" not in user_message


def test_empty_context_never_calls_the_model() -> None:
    wrapper = FakeWrapper(make_estimate())

    result = run(generate_estimate(make_query(), "", source_ids={1, 2}, wrapper=wrapper))

    assert result.grounded is False
    assert result.citations == []
    assert result.confidence_pct == 0
    # The point of the branch: no billed call, nothing answered from memory.
    assert wrapper.calls == []


def test_empty_context_with_no_source_ids_is_still_ungrounded() -> None:
    wrapper = FakeWrapper(make_estimate())

    result = run(generate_estimate(make_query(), "", source_ids=set(), wrapper=wrapper))

    assert result.grounded is False
    assert result.confidence_pct == 0
    assert wrapper.calls == []


def test_empty_context_returns_no_modules() -> None:
    result = run(
        generate_estimate(
            make_query(), "   \n\t ", source_ids={1}, wrapper=FakeWrapper(make_estimate())
        )
    )

    assert result.modules == []
    assert result.total_hours == 0
    assert result.grounded is False


def test_a_failing_wrapper_is_a_generation_error() -> None:
    secret = "credential-material-alpha"
    wrapper = FakeWrapper(error=RuntimeError(f"upstream 502 api_key={secret}"))

    with pytest.raises(GenerationError) as raised:
        run(
            generate_estimate(
                make_query(), CONTEXT, source_ids={1, 2}, wrapper=wrapper
            )
        )

    # The public message is what a client sees; the provider detail stays out.
    assert secret not in raised.value.public_message
