"""Wiring tests for the Session-12 quality stages (integration level).

The modules exist as pure functions; these tests prove the *chain* and the *route*
actually call them, and that a toggle actually changes behaviour. A module with no
caller is the failure this file exists to catch.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import app.generation.rag.orchestrator as orchestrator
from app.generation.rag.retrieval.schemas import RetrievedChunk
from tests.factories import build_settings


def _chunk(chunk_id: int, content: str = "One. Two. Three.") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=chunk_id,
        chunk_type="budget_component",
        content=content,
        estimated_hours=100.0,
    )


# --- the assemble route ----------------------------------------------------


def _assemble_payload(**extra) -> dict:
    chunk = _chunk(1, "Sentence one. Sentence two. Sentence three.")
    return {
        "chunks": [chunk.model_dump()],
        "max_tokens": 3000,
        **extra,
    }


def test_assemble_without_augment_is_unchanged(client) -> None:
    body = client.post("/v1/estimate/stages/assemble", json=_assemble_payload()).json()

    assert body["augmented"] is False


def test_assemble_with_augment_reports_it(client) -> None:
    body = client.post(
        "/v1/estimate/stages/assemble", json=_assemble_payload(augment=True)
    ).json()

    assert body["augmented"] is True
    assert body["sources"] == [1]


def test_augmenting_never_changes_the_citable_id_set(client) -> None:
    plain = client.post("/v1/estimate/stages/assemble", json=_assemble_payload()).json()
    augmented = client.post(
        "/v1/estimate/stages/assemble", json=_assemble_payload(augment=True)
    ).json()

    assert plain["sources"] == augmented["sources"]


def test_compression_shortens_the_assembled_context(client) -> None:
    payload = _assemble_payload(augment=True, compress=True, reorder=False)
    payload["chunks"][0]["content"] = "A. B. C. D. E. F."

    body = client.post("/v1/estimate/stages/assemble", json=payload).json()

    assert "F." not in body["context"]


# --- the chain -------------------------------------------------------------


class _FakeRetrieval:
    def __init__(self, chunks):
        self.chunks = chunks
        self.low_confidence = False


@pytest.fixture
def chain(monkeypatch):
    """Point the chain at fake retrieval/generation and record what it received."""

    seen: dict = {}

    async def _retrieve(**kwargs):
        return _FakeRetrieval([_chunk(1, "Alpha. Beta. Gamma."), _chunk(2, "Delta. Epsilon.")])

    async def _generate(query, context, *, source_ids, invalid_citation_ids=None, model=None):
        seen["context"] = context
        from app.generation.rag.schemas import EstimatedModule, EstimatedTask, GroundedEstimate

        return GroundedEstimate(
            summary="s",
            modules=[
                EstimatedModule(
                    name="M",
                    tasks=[
                        EstimatedTask(
                            name="t",
                            estimated_hours=100,
                            grounded=True,
                            sources=[
                                __import__(
                                    "app.generation.rag.schemas", fromlist=["SourceReference"]
                                ).SourceReference(chunk_id=1, document_id=1, evidence="e")
                            ],
                        )
                    ],
                    estimated_hours=100,
                )
            ],
            total_hours=100,
            confidence_pct=80,
            grounded=True,
        )

    async def _no_judge(*args, **kwargs):
        from app.generation.rag.schemas import HallucinationReport

        return HallucinationReport(
            total_lines=1, grounded_lines=1, degraded_lines=0, insufficient_lines=0
        )

    monkeypatch.setattr("app.generation.rag.retrieval.pipeline.retrieve", _retrieve)
    monkeypatch.setattr(orchestrator, "generate_estimate", _generate, raising=False)
    monkeypatch.setattr(
        "app.generation.rag.quality.hallucination.gate_estimate", _no_judge
    )
    return seen


def test_the_chain_augments_the_context_before_generating(monkeypatch, chain) -> None:
    """With augmentation on, the model must not see the fourth sentence."""
    monkeypatch.setattr(
        orchestrator, "get_settings", lambda: build_settings(AUGMENTATION_COMPRESS=True)
    )

    import asyncio

    from app.generation.rag.schemas import EstimateFromTranscriptRequest

    asyncio.run(
        orchestrator.estimate_from_transcript(
            EstimateFromTranscriptRequest(transcript="x" * 120)
        )
    )

    assert "Gamma" not in chain["context"]


def test_augmentation_can_be_switched_off_by_settings(monkeypatch, chain) -> None:
    monkeypatch.setattr(
        orchestrator, "get_settings", lambda: build_settings(AUGMENTATION_ENABLED=False)
    )

    import asyncio

    from app.generation.rag.schemas import EstimateFromTranscriptRequest

    asyncio.run(
        orchestrator.estimate_from_transcript(
            EstimateFromTranscriptRequest(transcript="x" * 120)
        )
    )

    assert "Gamma" in chain["context"]

# --- the verify route receives real chunks --------------------------------


def test_verify_accepts_chunks_as_json_objects(client) -> None:
    """``kept_chunks`` arrives as dicts over HTTP; the route must coerce them."""
    estimate = {
        "summary": "s",
        "modules": [{
            "name": "M", "estimated_hours": 900,
            "tasks": [{
                "name": "line", "estimated_hours": 900, "grounded": True,
                "sources": [{"chunk_id": 1, "document_id": 1, "evidence": "e"}],
            }],
        }],
        "total_hours": 900, "confidence_pct": 90, "grounded": True,
    }
    chunk = {
        "chunk_id": 1, "document_id": 1, "chunk_type": "budget_component",
        "content": "Estimated hours: 100", "estimated_hours": 100.0,
    }

    response = client.post(
        "/v1/estimate/stages/verify",
        json={"estimate": estimate, "kept_chunks": [chunk], "use_judge": False},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded_lines"] == 1
    assert body["lines"][0]["component"] == "line"


def test_verify_marks_an_ungrounded_line_insufficient(client) -> None:
    estimate = {
        "summary": "s",
        "modules": [{
            "name": "M", "estimated_hours": 0,
            "tasks": [{
                "name": "gap", "estimated_hours": None, "grounded": False,
                "rationale": "no evidence",
            }],
        }],
        "total_hours": 0, "confidence_pct": 20, "grounded": True,
    }

    body = client.post(
        "/v1/estimate/stages/verify",
        json={"estimate": estimate, "kept_chunks": [], "use_judge": False},
    ).json()

    assert body["insufficient_lines"] == 1
