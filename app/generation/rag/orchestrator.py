"""The T0B chain: transcript -> query -> chunks -> context -> estimate -> response.

The order is load-bearing and deliberately explicit here rather than hidden behind
a framework:

1. **idempotency lookup** — a replay must not pay for reformulation, retrieval or
   generation. Only runs when the client sent a key.
2. **reformulate** — transcript to ``EstimationQuery`` (peer module, imported
   lazily so this file imports even while that module is being written).
3. **retrieve** — ``search_query`` through the Session-10 pipeline. ``None`` on
   mode/rerank means "use ``Settings``".
4. **assemble** — chunks to ``<source>`` blocks; the same chunk list yields the
   ids the estimate is allowed to cite.
5. **generate** — one LLM turn (``estimator``).
6. **verify** — ``verify_citations`` returns a per-line ``CitationReport``, which
   is logged once as the ``citation_report`` event. On a dangling id exactly one
   corrective retry names the offending ids, then ``CitationValidationError``.
7. **store + return** — the completed response (report included) goes back under
   the idempotency key so step 1 can short-circuit next time.

Empty retrieval short-circuits before steps 5-6: there is nothing to ground the
estimate in, so the chain returns ``grounded=False`` with zero retries and an
all-zero report instead of asking the model to answer from memory.

Peer modules (``query_reformulator``, ``context_assembler``) are imported inside
the functions on purpose: their signatures are the contract, not their import
order, and a lazy import keeps this module importable mid-change.
"""

from __future__ import annotations

import time

import structlog

from app.config import get_settings
from app.generation.rag.errors import CitationValidationError
from app.generation.rag.estimator import generate_estimate, unavailable_estimate
from app.generation.rag.idempotency import get_idempotency_store, make_key
from app.generation.rag.observability import log_stage
from app.generation.rag.retrieval.schemas import RetrievedChunk
from app.generation.rag.schemas import (
    EstimateFromTranscriptRequest,
    EstimateFromTranscriptResponse,
    EstimationQuery,
    GroundedEstimate,
)
from app.generation.rag.validation import CitationReport, verify_citations

log = structlog.get_logger(__name__)


def _elapsed_ms(started: float) -> int:
    """Whole milliseconds since ``started``, never negative."""
    return int(max(0.0, (time.perf_counter() - started) * 1000))


def _log_citation_report(report: CitationReport, request_id: str | None) -> None:
    """Emit the single ``citation_report`` event for one run.

    One event, after the final verification: the counts a reader sees in the log
    are the counts the caller received, and a retried run reports the verdict on
    the estimate that was actually returned rather than the discarded first try.
    ``request_id`` correlates the line with the HTTP request and the other stage
    events.
    """
    log.info(
        "citation_report",
        request_id=request_id,
        total_lines=report.total_lines,
        grounded_lines=report.grounded_lines,
        dangling_lines=report.dangling_lines,
        insufficient_lines=report.insufficient_lines,
        verified_citations=report.verified_citations,
        dangling_citations=report.dangling_citations,
    )


async def _ground(
    query: EstimationQuery,
    request: EstimateFromTranscriptRequest,
    *,
    request_id: str | None = None,
) -> tuple[GroundedEstimate, list[RetrievedChunk], int, CitationReport]:
    """Retrieve, assemble, generate and verify (steps 3-6).

    Returns ``(estimate, chunks, validation_retries, report)`` where
    ``validation_retries`` is 0 or 1 and ``report`` describes the estimate that is
    actually returned. Raises ``CitationValidationError`` when the corrective
    retry did not resolve the dangling citations.
    """
    settings = get_settings()

    search_mode = request.search_mode or settings.RETRIEVAL_SEARCH_MODE
    rerank = settings.RERANKER_ENABLED if request.rerank is None else request.rerank

    # Lazy import: this module must stay importable without the retrieval extras,
    # and the pipeline resolves embedder/store only when it runs.
    from app.generation.rag.retrieval.pipeline import retrieve

    with log_stage(
        "retrieve", mode=search_mode, rerank=rerank, top_k=request.top_k
    ) as stage:
        result = await retrieve(
            query=query.search_query,
            top_k=request.top_k,
            recall_k=settings.RETRIEVAL_RECALL_TOP_K,
            search_mode=search_mode,
            rerank=rerank,
            rrf_k=settings.RRF_K,
            rerank_top_n=settings.RERANK_TOP_N,
            # The chain cares whether the corpus has an analogue at all. Without a
            # floor the vector branch always returns `k` chunks, so an
            # unrelated project would come back "grounded" on five irrelevant
            # budgets and a low confidence score nobody is obliged to read.
            distance_threshold=settings.RETRIEVAL_DISTANCE_THRESHOLD,
        )
        chunks = list(result.chunks)
        stage["retrieved"] = len(chunks)
        stage["low_confidence"] = result.low_confidence

    if not chunks:
        # Nothing retrieved: skip generation and validation entirely. ``assemble``
        # is skipped too — it rejects an empty list, and there is no context to
        # build. The report is still returned (all zeros) so the response shape
        # does not depend on whether the corpus had a hit.
        log.info("estimate_short_circuited", reason="no_chunks_retrieved")
        estimate = unavailable_estimate()
        report = verify_citations(estimate, set())
        _log_citation_report(report, request_id)
        return estimate, chunks, 0, report

    from app.generation.rag.context_assembler import assemble, sources_of

    # Session 12 augmentation runs on the retrieved chunks BEFORE assembly, so the
    # one inclusion decision (assemble / sources_of / included_chunks) still governs
    # all three consumers. It preserves every id, so citations stay valid.
    if settings.AUGMENTATION_ENABLED:
        from app.generation.rag.quality.augmentation import augment_chunks

        with log_stage("augmentation", chunks=len(chunks)) as stage:
            chunks = augment_chunks(
                chunks,
                compress=settings.AUGMENTATION_COMPRESS,
                reorder=settings.AUGMENTATION_REORDER,
            )
            stage["augmented"] = True

    with log_stage("assemble", chunks=len(chunks)) as stage:
        context = assemble(chunks)
        allowed_ids = sources_of(chunks)
        stage["sources"] = len(allowed_ids)
        stage["context_chars"] = len(context)

    with log_stage("generate", sources=len(allowed_ids)):
        estimate = await generate_estimate(query, context, source_ids=allowed_ids)

    with log_stage("validate_citations") as stage:
        report = verify_citations(estimate, allowed_ids)
        stage["total_lines"] = report.total_lines
        stage["dangling_lines"] = report.dangling_lines

    if report.has_dangling:
        # Exactly one corrective retry: the offending ids are named in the
        # prompt, so this is a directed fix rather than "try again".
        log.warning(
            "estimate_citations_dangling",
            dangling_ids=report.dangling_citations,
            dangling_lines=report.dangling_lines,
        )

        with log_stage("generate_retry", dangling_ids=len(report.dangling_citations)):
            retried = await generate_estimate(
                query,
                context,
                source_ids=allowed_ids,
                invalid_citation_ids=report.dangling_citations,
            )

        with log_stage("validate_citations_retry") as stage:
            retried_report = verify_citations(retried, allowed_ids)
            stage["total_lines"] = retried_report.total_lines
            stage["dangling_lines"] = retried_report.dangling_lines

        estimate = retried
        report = retried_report
        retries = 1
    else:
        retries = 0

    _log_citation_report(report, request_id)

    if report.has_dangling:
        # Logged above, so the failing counts are observable before the 502.
        raise CitationValidationError(
            "Estimate still cites chunk ids outside the retrieved context after "
            f"one corrective retry: {report.dangling_citations}"
        )

    # 6.5 Semantic hallucination gate (Session 12): referential integrity is not
    #     entailment. A deterministic anchor plus one batched judge grade every
    #     grounded line; a degraded line downgrades the confidence.
    if settings.HALLUCINATION_GATE_ENABLED and estimate.grounded:
        from app.generation.rag.quality.hallucination import gate_estimate

        with log_stage("hallucination_gate", request_id) as stage:
            gate = await gate_estimate(
                estimate,
                chunks,
                tolerance=settings.HALLUCINATION_NUMERIC_TOLERANCE,
                judge_model=settings.HALLUCINATION_JUDGE_MODEL,
            )
            stage["degraded_lines"] = gate.degraded_lines
        log.info(
            "hallucination_report",
            request_id=request_id,
            total_lines=gate.total_lines,
            grounded_lines=gate.grounded_lines,
            degraded_lines=gate.degraded_lines,
            insufficient_lines=gate.insufficient_lines,
        )
        if gate.has_degraded and estimate.confidence_pct > 40:
            estimate = estimate.model_copy(update={"confidence_pct": 40})

    return estimate, chunks, retries, report


async def estimate_from_transcript(
    request: EstimateFromTranscriptRequest,
) -> EstimateFromTranscriptResponse:
    """Run the full grounded-estimation chain for one transcript.

    Args:
        request: Validated body of ``POST /v1/estimate/from-transcript``.

    Returns:
        The estimate, plus the query, the retrieved chunks and the per-request
        observability fields (``retrieved``, ``cached``, ``validation_retries``,
        ``pipeline_ms``).

    Raises:
        ReformulationError: the transcript could not be interpreted (peer module).
        ContextAssemblyError: chunks could not be assembled into context (peer
            module; the empty-list case never reaches it).
        GenerationError: the model call failed.
        CitationValidationError: the estimate still cited unknown ids after the
            single corrective retry.
        RetrievalUnavailable: no embedder or no vector store is wired.
    """
    started = time.perf_counter()
    store = get_idempotency_store()
    cache_key = (
        make_key(request.idempotency_key, request.transcript)
        if request.idempotency_key
        else None
    )
    request_id = cache_key[:12] if cache_key else None

    if cache_key is not None:
        with log_stage("idempotency_lookup", request_id=request_id) as stage:
            cached = store.get(cache_key)
            stage["hit"] = cached is not None
        if cached is not None:
            # The stored response was served fresh once; this caller is a replay.
            # ``pipeline_ms`` keeps the original run's wall clock: it describes
            # how long the estimate took to produce, not how fast the cache is.
            return cached.model_copy(update={"cached": True})

    with log_stage(
        "reformulate", request_id=request_id, transcript_chars=len(request.transcript)
    ) as stage:
        # Lazy import: a peer owns this module; the chain only needs its signature.
        from app.generation.rag.query_reformulator import reformulate

        query = await reformulate(request.transcript)
        stage["query_source"] = query.source

    estimate, chunks, retries, report = await _ground(
        query, request, request_id=request_id
    )

    response = EstimateFromTranscriptResponse(
        estimate=estimate,
        query=query,
        chunks=chunks,
        retrieved=len(chunks),
        cached=False,
        validation_retries=retries,
        pipeline_ms=_elapsed_ms(started),
        citation_report=report,
    )

    if cache_key is not None:
        # Stored after success only: a failed chain must be retried, not replayed.
        with log_stage("idempotency_store", request_id=request_id):
            store.put(cache_key, response)

    log.info(
        "estimate_completed",
        request_id=request_id,
        retrieved=len(chunks),
        grounded=estimate.grounded,
        validation_retries=retries,
        dangling_citations=report.dangling_citations,
        pipeline_ms=response.pipeline_ms,
    )
    return response
