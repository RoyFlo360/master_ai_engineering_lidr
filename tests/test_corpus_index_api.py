"""Integration tests for ``/embeddings/index`` (Session 12).

A dedicated FastAPI app with the router mounted, a temp SQLite database for the
job rows, and the index service faked. No Postgres, no OpenAI, no network.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import persistence
from app.persistence.database import get_job_session_factory, get_session
from app.persistence.models import Base
from app.routers import corpus_index
from app.routers.corpus_index import router
from tests.factories import build_settings


def _budget(budget_id: str) -> dict:
    return {
        "budget_id": budget_id,
        "client_metadata": {"name": "ACME", "sector": "finance", "country": "ES"},
        "project_summary": "Mobile banking API with OAuth and PSD2.",
        "main_technology": "python",
        "year": 2024,
        "total_estimated_hours": 500,
        "components": [
            {
                "component_id": "AUTH-001",
                "name": "Auth",
                "description": "OAuth backend",
                "tech_stack": ["python"],
                "estimated_hours": 500,
                "complexity": "medium",
                "dependencies": [],
            }
        ],
    }


class _FakeService:
    async def expand(self, documents, *, document_type, chunk_type):
        from app.generation.rag.index_service import CorpusExpansionResult

        return CorpusExpansionResult(
            documents_total=len(documents),
            documents_processed=len(documents),
            duplicates_skipped=0,
        )


@pytest.fixture
def env(tmp_path):
    url = f"sqlite:///{(tmp_path / 'index.db').as_posix()}"
    build_settings(DATABASE_URL=url)
    engine = persistence.database.get_engine(url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    yield {"factory": factory, "url": url}
    persistence.database.dispose_engine(url)


def _session_dependency(env):
    def dependency():
        session = env["factory"]()
        try:
            yield session
        finally:
            session.close()

    return dependency


def _make_client(env, *, service=None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _session_dependency(env)
    app.dependency_overrides[get_job_session_factory] = lambda: env["factory"]
    override = service if service is not None else _FakeService()
    app.dependency_overrides[corpus_index.get_corpus_index_service] = lambda: override
    return TestClient(app)


def test_a_valid_run_returns_202_with_a_job(env) -> None:
    with _make_client(env) as client:
        response = client.post("/embeddings/index/runs", json={"documents": [_budget("B-1")]})

    assert response.status_code == 202
    body = response.json()
    assert body["documents_total"] == 1
    assert body["job_id"]


def test_polling_reaches_completed(env) -> None:
    with _make_client(env) as client:
        job_id = client.post(
            "/embeddings/index/runs", json={"documents": [_budget("B-1")]}
        ).json()["job_id"]
        view = client.get(f"/embeddings/index/jobs/{job_id}")

    assert view.status_code == 200
    assert view.json()["status"] == "completed"


def test_an_unknown_job_is_404(env) -> None:
    with _make_client(env) as client:
        response = client.get(
            "/embeddings/index/jobs/00000000-0000-0000-0000-000000000000"
        )

    assert response.status_code == 404


def test_more_than_the_document_cap_is_422(env) -> None:
    documents = [_budget(f"B-{i}") for i in range(201)]

    with _make_client(env) as client:
        response = client.post("/embeddings/index/runs", json={"documents": documents})

    assert response.status_code == 422


def test_an_unknown_field_is_422(env) -> None:
    with _make_client(env) as client:
        response = client.post(
            "/embeddings/index/runs", json={"documents": [_budget("B-1")], "surprise": True}
        )

    assert response.status_code == 422


def test_no_service_is_a_generic_500(env) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _session_dependency(env)
    app.dependency_overrides[get_job_session_factory] = lambda: env["factory"]
    app.dependency_overrides[corpus_index.get_corpus_index_service] = lambda: None

    with TestClient(app) as client:
        response = client.post("/embeddings/index/runs", json={"documents": [_budget("B-1")]})

    assert response.status_code == 500
    assert "OPENAI" not in response.text
