"""Contracts for the grounded-estimation chain (Session 9 live layer, T0B).

The retrieval half lives in ``retrieval/schemas.py`` (:class:`RetrievedChunk` and
friends). This module holds the *generation* half:

    transcript ─► EstimationQuery ─► retrieved chunks ─► GroundedEstimate

The two meet at ``RetrievedChunk``: the assembler consumes exactly what
``retrieval.pipeline.retrieve`` produces, so the chain never re-implements
retrieval.

Design notes
------------
* ``EstimationQuery`` is the reformulator's structured output. It carries both a
  human-readable ``summary`` and a canonical ``search_query`` — the string that
  is actually embedded and run through the lexical branch. They are separate on
  purpose: a transcript is not a query, and the summary is for the answer while
  the search string is for the index.
* ``GroundedEstimate.citations`` is not decoration. ``validation.py`` checks that
  every cited ``chunk_id`` was actually in the retrieved set, and refuses an
  estimate that cites something it was never shown.
* Session 11 makes every *line* an evidence claim. ``EstimatedTask`` carries its
  own ``sources`` (``chunk_id``, ``document_id`` and the verbatim span it quotes)
  plus a ``grounded`` flag, and the model validator rejects the four
  inconsistent combinations. Referential integrity alone cannot catch a real
  citation next to an invented number; a line that cannot be grounded must say
  so and carry no hours at all.
* ``grounded`` is the honesty flag. When nothing was retrieved (or everything was
  filtered out), the estimate is returned with ``grounded=False`` and
  ``citations=[]`` rather than silently answered from the model's memory.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.schemas.agent_trace import AgentTrace
from app.generation.rag.validation import CitationReport

#: Bounds. Kept as module constants so tests and the router agree.
MAX_TRANSCRIPT_CHARS = 50_000
MIN_TRANSCRIPT_CHARS = 100
MAX_SEARCH_QUERY_CHARS = 2_000
MAX_SUMMARY_CHARS = 2_000
MAX_MODULES = 20
MAX_TASKS_PER_MODULE = 30
MAX_NAME_CHARS = 200
MAX_CITATION_CLAIM_CHARS = 500
MAX_EVIDENCE_CHARS = 1000
MAX_IDEMPOTENCY_KEY_CHARS = 128


class EstimationQuery(BaseModel):
    """What the transcript actually asks for, distilled.

    Produced by ``query_reformulator``. Everything except ``summary`` and
    ``search_query`` is optional: a rambling transcript may not state a sector or
    a technology, and inventing one would poison the retrieval filters.
    """

    summary: str = Field(
        min_length=1,
        max_length=MAX_SUMMARY_CHARS,
        description="Two or three sentences describing the project to estimate.",
    )
    search_query: str = Field(
        min_length=1,
        max_length=MAX_SEARCH_QUERY_CHARS,
        description="Canonical search string embedded and run through the lexical "
        "branch. Domain terms preserved, no invented requirements.",
    )
    sector: str | None = Field(
        default=None,
        max_length=MAX_NAME_CHARS,
        description="Client sector when the transcript states one; used as a filter, "
        "so a guess is worse than None.",
    )
    technologies: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Technologies explicitly named in the transcript.",
    )
    project_year: int | None = Field(
        default=None, ge=2000, le=2100, description="Year when the transcript states one."
    )
    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="How complete the brief is. Low confidence must not silently "
        "become a confident estimate downstream.",
    )
    source: Literal["llm", "fallback"] = Field(
        default="llm",
        description="'fallback' when the LLM was unavailable and the query was "
        "built by truncating the transcript. Downstream confidence is capped.",
    )


class Citation(BaseModel):
    """One claim in the estimate, tied to the chunk that supports it."""

    chunk_id: int = Field(description="RetrievedChunk.chunk_id this claim rests on.")
    budget_id: str | None = Field(
        default=None, description="Parent budget, copied from the chunk metadata."
    )
    claim: str = Field(
        min_length=1,
        max_length=MAX_CITATION_CLAIM_CHARS,
        description="What the estimate asserts that this chunk supports.",
    )


class SourceReference(BaseModel):
    """The evidence one estimate line rests on, quoted rather than paraphrased.

    ``chunk_id`` and ``document_id`` are the two ids the ``<source>`` block
    carries, so a reader can go from a line back to a concrete historical budget.
    ``evidence`` is the span the model is quoting: verbatim, and capped, because
    an unbounded quote is a second answer smuggled into the citation field.
    """

    chunk_id: int = Field(description="RetrievedChunk.chunk_id this line rests on.")
    document_id: int = Field(
        description="Parent document id, copied from the same <source> block."
    )
    evidence: str = Field(
        min_length=1,
        max_length=MAX_EVIDENCE_CHARS,
        description="The verbatim span from the chunk that supports the line: "
        "copied, never paraphrased.",
    )


class EstimatedTask(BaseModel):
    """One line of the estimate, either evidenced or explicitly unsupported.

    The four rules the validator enforces are the reason the fields are coupled:
    ``grounded`` with no evidence is an unsupported claim wearing a badge,
    ``grounded=False`` with evidence is contradictory, and ``grounded=False``
    with hours is the exact failure this session exists to prevent — an invented
    number next to no evidence.
    """

    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    estimated_hours: int | None = Field(
        default=None,
        ge=0,
        le=10_000,
        description="Hours for this line. None when the line is ungrounded: an "
        "unsupported line reports what is missing, not a number.",
    )
    rationale: str | None = Field(
        default=None,
        description="Why the line is sized this way, or — when ungrounded — what "
        "the retrieved evidence does not cover.",
    )
    grounded: bool = Field(
        default=False,
        description="True only when this line cites retrieved evidence. False "
        "means the line is explicitly unsupported and carries no hours.",
    )
    sources: list[SourceReference] = Field(
        default_factory=list,
        description="The evidence this line rests on. Required when grounded, "
        "forbidden otherwise.",
    )

    @model_validator(mode="after")
    def _enforce_line_grounding(self) -> "EstimatedTask":
        """Reject the three contradictory shapes before any caller sees them."""
        if self.grounded and not self.sources:
            raise ValueError(
                "A grounded line must cite at least one source: grounded=True "
                "requires a non-empty sources list."
            )
        if not self.grounded and self.sources:
            raise ValueError(
                "An ungrounded line must not cite sources: set grounded=True when "
                "the line rests on retrieved evidence, or drop the sources."
            )
        if not self.grounded and self.estimated_hours is not None:
            raise ValueError(
                "An ungrounded line must not carry hours: an unsupported line has "
                "estimated_hours=None and a rationale naming what is missing."
            )
        return self


class EstimatedModule(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    tasks: list[EstimatedTask] = Field(min_length=1, max_length=MAX_TASKS_PER_MODULE)
    estimated_hours: int = Field(ge=0, le=100_000)


class GroundedEstimate(BaseModel):
    """The estimate, with its evidence attached."""

    summary: str = Field(min_length=1, max_length=MAX_SUMMARY_CHARS)
    modules: list[EstimatedModule] = Field(default_factory=list, max_length=MAX_MODULES)
    total_hours: int = Field(ge=0, le=1_000_000)
    citations: list[Citation] = Field(default_factory=list)
    confidence_pct: int = Field(ge=0, le=100)
    grounded: bool = Field(
        description="False when no retrieved chunk reached the prompt. A caller "
        "must not present an ungrounded estimate as evidence-backed."
    )


# ---------------------------------------------------------------------------
# Session 12 — semantic hallucination gate.
#
# ``verify_citations`` (spec 018) proves REFERENTIAL integrity: the cited chunk
# was retrieved. It cannot prove the number is ENTAILED by that chunk. The gate
# adds the semantic layer: a deterministic numeric anchor plus one batched judge
# call grading every grounded line grounded / degraded / insufficient.
# ---------------------------------------------------------------------------

LineGateStatus = Literal["grounded", "degraded", "insufficient"]


class LineVerdict(BaseModel):
    """The strict judge's verdict for one grounded line.

    ``line_index`` is the 0-based position in the grounded-line list the gate sent,
    which is how a batched response maps back to a line without the model having to
    echo free-text identifiers.
    """

    line_index: int = Field(ge=0, description="0-based index into the grounded lines sent.")
    entailed: bool = Field(
        description="True iff the cited evidence supports the line's hours/scope."
    )
    reason: str = Field(default="", description="One-sentence justification.")


class JudgeVerdicts(BaseModel):
    """The judge's full batched response: one verdict per grounded line."""

    verdicts: list[LineVerdict] = Field(default_factory=list)


class LineGate(BaseModel):
    """Graded semantic-gate result for one estimate line."""

    module: str
    component: str
    status: LineGateStatus
    numeric_deviation: float | None = Field(
        default=None,
        ge=0.0,
        description="Relative gap between the line's hours and the deterministic "
        "anchor (|line - anchor| / anchor). None when no anchor was available.",
    )
    reason: str = Field(default="", description="Why the line was degraded.")


class HallucinationReport(BaseModel):
    """Aggregate of the semantic gate over an estimate's lines."""

    total_lines: int = Field(ge=0)
    grounded_lines: int = Field(ge=0)
    degraded_lines: int = Field(ge=0)
    insufficient_lines: int = Field(ge=0)
    lines: list[LineGate] = Field(default_factory=list)

    @property
    def has_degraded(self) -> bool:
        """True when any grounded line failed the semantic check."""
        return self.degraded_lines > 0


class VerifyRequest(BaseModel):
    """Payload for ``POST /v1/estimate/stages/verify``."""

    model_config = {"extra": "forbid"}

    estimate: GroundedEstimate
    kept_chunks: list = Field(
        default_factory=list, description="list[RetrievedChunk]; loose to avoid a cycle."
    )
    use_judge: bool = Field(
        default=True,
        description="False runs only the free deterministic anchor (no LLM call).",
    )


class EstimateFromTranscriptRequest(BaseModel):
    """Payload for ``POST /v1/estimate/from-transcript``."""

    model_config = {"extra": "forbid"}

    transcript: str = Field(
        min_length=MIN_TRANSCRIPT_CHARS, max_length=MAX_TRANSCRIPT_CHARS
    )
    idempotency_key: str | None = Field(
        default=None,
        max_length=MAX_IDEMPOTENCY_KEY_CHARS,
        description="Replays the same estimate for the same key instead of paying "
        "for a second generation.",
    )
    top_k: int = Field(default=5, ge=1, le=50)
    rerank: bool | None = Field(
        default=None, description="None defers to Settings.RERANKER_ENABLED."
    )
    search_mode: Literal["vector", "hybrid"] | None = Field(
        default=None, description="None defers to Settings.RETRIEVAL_SEARCH_MODE."
    )


class EstimateFromTranscriptResponse(BaseModel):
    """What the chain returns. Every field is observable on purpose."""

    estimate: GroundedEstimate
    query: EstimationQuery
    chunks: list  # list[RetrievedChunk]; loose to avoid a circular import
    retrieved: int = Field(ge=0)
    cached: bool = Field(description="True when replayed from the idempotency store.")
    validation_retries: int = Field(ge=0, le=1)
    pipeline_ms: int = Field(ge=0)
    citation_report: CitationReport = Field(
        description="Per-line citation verdict for this estimate: which lines are "
        "grounded, which cite ids that were never retrieved, and which are "
        "explicitly unsupported."
    )


class StageEnvelope(BaseModel):
    """Common shape for the four stateless stage endpoints."""
    stage: Literal["reformulate", "retrieve", "assemble", "generate"]
    latency_ms: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Session 13 — the estimation wizard (Session 12-live parity).
#
# The deterministic wizard and the two-phase agent share these contracts. Hours
# are the unit (the product contract), never engineer-days. A structure-only tree
# has no hours yet, so it is a separate model from ``GroundedEstimate`` — whose
# ``total_hours`` and per-module ``estimated_hours`` are required ints.
# ---------------------------------------------------------------------------

Confidence = Literal["low", "medium", "high"]


class HourRange(BaseModel):
    """A contradicting-historical-hours range (the synthesis output)."""

    low: int = Field(ge=0)
    high: int = Field(ge=0)
    point: int | None = Field(default=None, ge=0)
    reason: str


class TaskItem(BaseModel):
    """One task in a proposed module→task structure (no hours yet)."""

    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    description: str | None = None
    grounded: bool = Field(
        default=False,
        description="True once a per-task hours pass grounded this task; False in a "
        "structure-only proposal.",
    )
    sources: list[SourceReference] = Field(default_factory=list)


class WorkModule(BaseModel):
    """A functional module the structure proposes, with its tasks."""

    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    description: str | None = None
    tasks: list[TaskItem] = Field(default_factory=list)


class StructureEstimate(BaseModel):
    """A module→task structure, no hours. Tool output only."""

    summary: str = Field(min_length=1, max_length=MAX_SUMMARY_CHARS)
    modules: list[WorkModule] = Field(default_factory=list)
    confidence: Confidence = "medium"
    reasoning: str | None = None


class GenerateResult(BaseModel):
    """Response of the structure phase (deterministic /stages/structure and /agent/structure)."""

    estimate: StructureEstimate
    agent_trace: AgentTrace | None = Field(
        default=None,
        description="The agent's reason→act→observe trace when the structure was "
        "proposed by the agent; None on the deterministic path.",
    )


class TaskNeighbor(BaseModel):
    """One historical analog the per-task consensus weighted."""

    chunk_id: int
    budget_id: str | None = None
    estimated_hours: int = Field(ge=0)
    distance: float = Field(ge=0.0)


class TaskHoursEstimate(BaseModel):
    """Per-task hours from the distance-weighted consensus."""

    module: str
    task: str
    description: str | None = None
    estimated_hours: int | None = Field(
        default=None,
        description="None when no historical analog was under the distance threshold "
        "(``has_match=False``); never an invented 0.",
    )
    reliability: float | None = Field(default=None, ge=0.0, le=1.0)
    has_match: bool = False
    hours_range: HourRange | None = None
    neighbors: list[TaskNeighbor] = Field(default_factory=list)


class TaskInput(BaseModel):
    """A task submitted for per-task hours."""

    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    description: str | None = None


class TaskHoursModuleInput(BaseModel):
    """One module with its tasks, submitted to /tasks/hours or /agent/hours."""

    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    description: str | None = None
    tasks: list[TaskInput] = Field(min_length=1)


class TaskHoursResult(BaseModel):
    """Response of the hours phase, in submitted order."""

    tasks: list[TaskHoursEstimate] = Field(default_factory=list)
    agent_trace: AgentTrace | None = Field(
        default=None,
        description="The agent's recovery trace when it re-searched flagged tasks; "
        "None on the deterministic path, an empty trace when nothing was flagged.",
    )


class StructureRequest(BaseModel):
    """Body of ``POST /v1/estimate/stages/structure``."""

    model_config = {"extra": "forbid"}

    query: EstimationQuery


class TaskHoursRequest(BaseModel):
    """Body of ``POST /v1/estimate/tasks/hours``."""

    model_config = {"extra": "forbid"}

    modules: list[TaskHoursModuleInput] = Field(min_length=1)
    search_top_k: int | None = Field(default=None, ge=1, le=50)
    search_distance_threshold: float | None = Field(default=None, ge=0.0, le=2.0)


AgentReasoningEffort = Literal["minimal", "low", "medium", "high"]


class AgentStructureRequest(BaseModel):
    """Body of ``POST /v1/estimate/agent/structure``."""

    model_config = {"extra": "forbid"}

    query: EstimationQuery
    model: str | None = None
    reasoning_effort: AgentReasoningEffort | None = None
    persona: str | None = Field(default=None, max_length=2_000)


class AgentHoursRequest(BaseModel):
    """Body of ``POST /v1/estimate/agent/hours``."""

    model_config = {"extra": "forbid"}

    modules: list[TaskHoursModuleInput] = Field(min_length=1)
    model: str | None = None
    reasoning_effort: AgentReasoningEffort | None = None
    max_iterations: int | None = Field(default=None, ge=1, le=20)
    search_top_k: int | None = Field(default=None, ge=1, le=30)
    search_distance_threshold: float | None = Field(default=None, ge=0.0, le=2.0)
    persona: str | None = Field(default=None, max_length=2_000)
