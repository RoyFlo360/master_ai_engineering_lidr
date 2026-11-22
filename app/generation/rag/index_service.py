"""Incremental corpus expansion (Session 12).

Grows the corpus one document at a time through the existing ``RagIngestService``,
so the single-transaction guarantee and the duplicate-``source_path`` 409 hold for
every document. A batch in one transaction would roll back the healthy documents
when one is bad, so it is deliberately not done.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CorpusExpansionResult:
    documents_total: int
    documents_processed: int
    duplicates_skipped: int


class CorpusIndexService:
    """Adds a batch of documents to the corpus, one ingest per document."""

    def __init__(self, ingest: object) -> None:
        self._ingest = ingest

    async def expand(self, documents, *, document_type: str, chunk_type: str) -> CorpusExpansionResult:
        processed = 0
        duplicates = 0
        for index, budget in enumerate(documents):
            source_path = f"index-run::{document_type}::{index}::{budget.budget_id}"
            try:
                await self._ingest.ingest(  # type: ignore[attr-defined]
                    source_path=source_path,
                    document_type=document_type,
                    budget=budget,
                )
                processed += 1
            except Exception as exc:  # noqa: BLE001 - a duplicate is not a failure
                if "already ingested" in str(exc).lower() or "409" in str(exc):
                    duplicates += 1
                    continue
                log.warning("corpus_expansion_document_failed", index=index, error=str(exc)[:200])
                raise
        log.info(
            "corpus_expansion_done",
            total=len(documents),
            processed=processed,
            duplicates=duplicates,
        )
        return CorpusExpansionResult(
            documents_total=len(documents),
            documents_processed=processed,
            duplicates_skipped=duplicates,
        )
