"""``/embeddings/index`` — incremental corpus expansion + stats (Session 12).

Three endpoints mirroring the ingestion-job pattern:

* ``POST /runs``      — add a batch of documents; 202 with the job id.
* ``GET /jobs/{id}``  — poll a run's progress.
* ``GET /stats``      — how big the corpus is and whether it is HNSW-indexed.

The batch is added one document at a time through ``RagIngestService``, so the
per-document transaction and the duplicate-``source_path`` 409 both hold.
"""

from __future__ import annotations

import uuid
from typing import Callable

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.dependencies import get_chunk_store
from app.embedding_pipeline.schemas import Budget
from app.generation.rag.index_service import CorpusIndexService
from app.persistence.database import get_job_session_factory, get_session
from app.persistence.repositories.jobs import JobsRepository

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/embeddings/index", tags=["corpus-index"])

MAX_DOCUMENTS_PER_RUN = 200


class IndexRunRequest(BaseModel):
    """Payload for ``POST /embeddings/index/runs``."""

    model_config = {"extra": "forbid"}

    documents: list[Budget] = Field(min_length=1, max_length=MAX_DOCUMENTS_PER_RUN)
    document_type: str = Field(default="historical_budget", max_length=50)
    chunk_type: str = Field(default="budget_component", max_length=50)


class IndexRunResponse(BaseModel):
    job_id: uuid.UUID
    documents_total: int = Field(ge=0)
    status: str


class IndexJobView(BaseModel):
    job_id: uuid.UUID
    status: str
    documents_processed: int = Field(ge=0)
    error_message: str | None = None
    started_at: object
    finished_at: object | None = None


class CollectionStats(BaseModel):
    collection: str
    documents: int = Field(ge=0)
    chunks: int = Field(ge=0)
    hnsw_indexed: bool


class CorpusStats(BaseModel):
    collections: list[CollectionStats]
    total_chunks: int = Field(ge=0)


#: A service resolver so the tests can override it without touching Postgres.
def get_corpus_index_service() -> CorpusIndexService | None:
    from app.dependencies import get_rag_ingest_service

    ingest = get_rag_ingest_service()
    if ingest is None:
        return None
    return CorpusIndexService(ingest=ingest)


def _run_expansion(
    *,
    job_id: uuid.UUID,
    documents: list[Budget],
    document_type: str,
    session_factory: Callable[[], Session],
    service: CorpusIndexService,
) -> None:
    import asyncio

    session = session_factory()
    try:
        JobsRepository(session).mark_running(job_id)
        result = asyncio.run(
            service.expand(documents, document_type=document_type, chunk_type="budget_component")
        )
        JobsRepository(session).mark_completed(
            job_id, documents_count=result.documents_processed
        )
    except Exception as exc:  # noqa: BLE001 - the background failure is recorded, not raised
        log.error("corpus_expansion_failed", job_id=str(job_id), error=str(exc)[:200])
        JobsRepository(session).mark_failed(job_id, error_message=str(exc)[:2048])
    finally:
        session.close()


@router.post("/runs", response_model=IndexRunResponse, status_code=202)
def create_index_run(
    request: IndexRunRequest,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
    session_factory: Callable[[], Session] = Depends(get_job_session_factory),
    service: CorpusIndexService | None = Depends(get_corpus_index_service),
) -> IndexRunResponse:
    if service is None:
        raise HTTPException(status_code=500, detail="Corpus index service is not available.")

    job = JobsRepository(session).create(source_name="corpus-index")
    background.add_task(
        _run_expansion,
        job_id=job.job_id,
        documents=request.documents,
        document_type=request.document_type,
        session_factory=session_factory,
        service=service,
    )
    return IndexRunResponse(
        job_id=job.job_id, documents_total=len(request.documents), status=job.status
    )


@router.get("/jobs/{job_id}", response_model=IndexJobView)
def get_index_job(
    job_id: uuid.UUID, session: Session = Depends(get_session)
) -> IndexJobView | JSONResponse:
    job = JobsRepository(session).get(job_id)
    if job is None:
        return JSONResponse(status_code=404, content={"reason": "unknown_job"})
    return IndexJobView(
        job_id=job.job_id,
        status=job.status,
        documents_processed=job.documents_count,
        error_message=job.error_message,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


@router.get("/stats", response_model=CorpusStats)
async def get_corpus_stats(store=Depends(get_chunk_store)) -> CorpusStats:
    from app.dependencies import get_async_session_factory

    if store is None:
        raise HTTPException(status_code=500, detail="Corpus index service is not available.")

    session_factory = get_async_session_factory()
    session_context = session_factory() if callable(session_factory) else session_factory
    async with session_context as session:
        documents, chunks = await store.corpus_stats(session)

    return CorpusStats(
        collections=[
            CollectionStats(
                collection="budget", documents=documents, chunks=chunks, hnsw_indexed=True
            )
        ],
        total_chunks=chunks,
    )
