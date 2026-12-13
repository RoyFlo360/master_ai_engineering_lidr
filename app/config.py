from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve .env from the project root so settings load the same way regardless of
# the current working directory the server is started from.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# DeepSeek is the default provider. The model id lives here once so the raw DeepSeek
# name (LLM_MODEL, which llm_service sends to the DeepSeek API) and the LiteLLM form
# (PRIMARY_MODEL) cannot drift apart.
DEEPSEEK_MODEL = "deepseek-flash"

# The fallback deployment, shared with the Streamlit clients' sidebar so the label
# they show cannot drift from what the API actually routes to. `gpt-4o-mini` is the
# auxiliary model already used by the critic, the summarizer and the metadata
# extractor, it is priced in `llm_wrapper.MODEL_COSTS`, and it routes to
# OPENAI_API_KEY (see `_api_key_for`). It replaced `claude-haiku-4-5-20251001` on
# 2026-11-15: the same provider family as the auxiliary calls, at a tenth of the
# price per output token, and no ANTHROPIC_API_KEY required.
DEFAULT_FALLBACK_MODEL = "gpt-4o-mini"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8")
    #session 2
    OPENAI_API_KEY: str | None = None
    ANTHROPIC_API_KEY: str | None = None
    DEEPSEEK_API_KEY: str | None = None
    LLM_PROVIDER: Literal["deepseek", "anthropic"] = "deepseek"
    LLM_MODEL: str = DEEPSEEK_MODEL
    APP_ENV: Literal["development", "staging", "production"] = "development"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "DEBUG"
    #session 3
    PRIMARY_MODEL: str = f"deepseek/{DEEPSEEK_MODEL}"
    FALLBACK_MODEL: str = DEFAULT_FALLBACK_MODEL
    LLM_TIMEOUT: int = 30
    LLM_RETRIES: int = 2
    # One source of truth for the output cap: the request may override it per call.
    MAX_OUTPUT_TOKENS: int = 8000
    # DeepSeek runs in thinking mode by default and bills the chain of thought as
    # output tokens (measured: 4363 billed against 1812 characters of answer).
    # Off by default to keep estimations cheap; set true to get the reasoning back.
    ENABLE_THINKING: bool = False
    REDIS_URL: str = "redis://localhost:6379"
    CACHE_TTL: int = 86400
    # Session 5 — conversational sessions, attachments, guardrails, semantic cache.
    # Per-attachment cap on extracted text. 60_000 so the stress corpus's 50 KB
    # point sits just under the cap and its 100 KB point triggers truncation.
    MAX_ATTACHMENT_CHARS: int = 60_000
    MAX_CONVERSATION_TURNS: int = 6
    METADATA_EXTRACTOR_MODEL: str = "gpt-4o-mini"
    # Metadata is refreshed heuristically; the LLM extractor only runs when the
    # heuristic finds no project name/team/technology for the turn.
    METADATA_LLM_FALLBACK: bool = True
    # Session 6 — hybrid memory compression, dynamic tier, Actor-Critic-Boss.
    # Anchor detector: "heuristic" (regex over key phrases) or "llm" (binary
    # classifier via Instructor). Heuristic is the default for cost.
    ANCHOR_DETECTION_MODE: Literal["heuristic", "llm"] = "heuristic"
    # Cheap model used by the cumulative summarizer (history compression).
    COMPRESSION_MODEL: str = "gpt-4o-mini"
    # Conversational prompt version used by ``estimate_conversational``.
    # v2 = pre-live-session baseline. v3 = adds <audience> driven by tier and an
    # optional <critic_feedback> block consumed by the Boss.
    CONVERSATIONAL_PROMPT_VERSION: str = "v3"
    # Critic model (read-only auditor; cheap is fine).
    CRITIC_MODEL: str = "gpt-4o-mini"
    # Fallback for the auxiliary calls (metadata extractor, summarizer, critic,
    # anchor classifier). Those default to an OpenAI model; if that provider is
    # unavailable (no credits / quota), retry the call once on this model.
    # Empty string disables the fallback.
    AUX_FALLBACK_MODEL: str | None = "deepseek/deepseek-flash"
    # Max iterations the Boss may drive (each = 1 actor + 1 critic call).
    # Three is the practical floor: one initial draft + two directed retries.
    BOSS_MAX_ITERATIONS: int = 3
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    SEMANTIC_CACHE_THRESHOLD: float = 0.92
    SEMANTIC_CACHE_TTL: int = 86400
    SEMANTIC_CACHE_LOG_ONLY: bool = False

    # Session 10 — hybrid retrieval (full-text + vector, fused with RRF) and
    # cross-encoder reranking. These are the knobs the four evaluation
    # configurations (vector/hybrid x rerank on/off) are built from; every one of
    # them must be changeable without editing code.
    #
    # Note: the full-text configuration is NOT here. It lives beside the SQL that
    # uses it (`FTS_REGCONFIG` in `app/embedding_pipeline/store/repository.py`)
    # and must match the migration's `to_tsvector(...)` literal exactly. Making it
    # a setting would let an .env value silently disagree with the generated
    # column, which bypasses the GIN index without failing anything.
    # Default retrieval mode. "vector" reproduces the pre-Session-10 behaviour.
    RETRIEVAL_SEARCH_MODE: Literal["vector", "hybrid"] = "vector"
    # RRF smoothing constant (Cormack et al. default). Larger = a chunk must rank
    # well in BOTH branches to win; smaller = a single #1 can dominate.
    RRF_K: int = Field(default=60, ge=1, le=1_000)
    # Recall-then-rerank width: fetch this many candidates, then let the
    # cross-encoder cut them down to RERANK_TOP_N. This is the expensive knob —
    # it drives both the SQL LIMIT and the cross-encoder batch size.
    RETRIEVAL_RECALL_TOP_K: int = Field(default=50, ge=1, le=200)
    RERANK_TOP_N: int = Field(default=5, ge=1, le=50)
    # Whether reranking runs when the request does not say. Off by default: the
    # model is a ~120 MB download and the cheap path must stay cheap.
    RERANKER_ENABLED: bool = False
    # Multilingual cross-encoder (ES+EN), small enough to run on CPU.
    RERANKER_MODEL: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    # Cosine-distance floor for the grounded-estimation chain. `/v1/retrieval/search`
    # deliberately does not apply a floor by default (a caller wants to see the
    # nearest chunks even when they are poor); the chain does, because "the corpus
    # has no analogue for this project" is a result it must be able to report.
    # Calibrated on this corpus on 2026-11-08: relevant queries land at 0.43–0.60,
    # an unrelated topic ("satellite imagery of coral reefs") at 0.71–0.72. Re-tune
    # if the embedding model or the chunking template changes.
    RETRIEVAL_DISTANCE_THRESHOLD: float = Field(default=0.65, ge=0.0, le=2.0)

    # --- Session 12 fields (hand-written agentic layer) -------------------------
    # The agent drives a MANUAL tool loop over the raw OpenAI Responses API. This is
    # the one deliberate exception to "everything goes through LLMWrapper", because
    # seeing the reason->act->observe loop is the exercise. Plain settings, not
    # runtime-config: there is no per-request override for the model here.
    AGENT_MODEL: str = "gpt-5-mini"
    AGENT_REASONING_EFFORT: Literal["minimal", "low", "medium", "high"] = "medium"
    # Safeguard against a runaway loop, on top of the natural stop (a turn with no
    # more tool calls). One iteration == one Responses API round-trip.
    AGENT_MAX_ITERATIONS: int = Field(default=10, ge=1, le=50)
    # Retrieval knobs the search_budgets tool passes to retrieve(). Looser than the
    # chain's floor on purpose: the agent issues many narrow per-component queries.
    AGENT_SEARCH_TOP_K: int = Field(default=5, ge=1, le=50)
    AGENT_SEARCH_DISTANCE_THRESHOLD: float = Field(default=0.6, ge=0.0, le=2.0)
    # The judge / compression model for the Session-12 quality stages. gpt-4o-mini is
    # cheap, already priced in llm_wrapper.MODEL_COSTS, and enough for a classifier.
    HALLUCINATION_JUDGE_MODEL: str = "gpt-4o-mini"
    HALLUCINATION_NUMERIC_TOLERANCE: float = Field(default=0.5, ge=0.0, le=5.0)
    # Whether the chain runs the semantic gate after citation validation. On by
    # default; the runtime toggle overrides this without a restart.
    HALLUCINATION_GATE_ENABLED: bool = True
    # Context augmentation (Session 12): compress each source and edge-load the
    # order before assembly. Both passes are free; the reorder is a pure transform.
    AUGMENTATION_ENABLED: bool = True
    AUGMENTATION_COMPRESS: bool = True
    AUGMENTATION_REORDER: bool = True
    # Two-stage hours synthesis on contradicting sources. Consumed by
    # ``task_hours.estimate_all`` (spec 024): when on, a task whose neighbours
    # disagree by more than TASK_HOURS_CONTRADICTION_THRESHOLD reports an HourRange
    # instead of a false point. Also a runtime toggle in BOOLEAN_KEYS.
    SYNTHESIS_ENABLED: bool = False

    # Session 13 — per-task hours consensus over the historical-task corpus.
    # The distance floor is looser than the grounded chain's 0.65 on purpose: a
    # per-task query is short and the corpus is task-granular, so a strict floor
    # would starve most tasks. The contradiction threshold is a coefficient of
    # variation: above it the neighbours disagree enough to report a range.
    TASK_HOURS_TOP_K: int = Field(default=5, ge=1, le=50)
    TASK_HOURS_DISTANCE_THRESHOLD: float = Field(default=0.65, ge=0.0, le=2.0)
    TASK_HOURS_CONTRADICTION_THRESHOLD: float = Field(default=0.35, ge=0.0, le=1.0)
    # Reliability below which a grounded task is worth an agent recovery search.
    TASK_HOURS_LOW_RELIABILITY: float = Field(default=0.35, ge=0.0, le=1.0)

    # Session 13 — the LangGraph estimation graph + Logfire observability.
    # Both models are in ``MODEL_COSTS`` (llm_wrapper). Extraction/classification
    # are simple structured calls a small model handles; consolidation must fill
    # a numeric field reliably, so it defaults to the stronger gpt-4o.
    GRAPH_EXTRACTION_MODEL: str = "gpt-4o-mini"
    GRAPH_GENERATION_MODEL: str = "gpt-4o"
    # Logfire service name. No LOGFIRE_TOKEN => spans run locally, export nothing.
    LOGFIRE_SERVICE_NAME: str = "estimator"

    # Session 13 (live) — the multi-agent orchestration. Each agent is sized to its
    # job: the classifier and the analysis report are structured calls a small model
    # handles; the commercial proposal is client-facing and gets the strong model.
    GRAPH_CLASSIFIER_MODEL: str = "gpt-4o-mini"
    GRAPH_ANALYSIS_MODEL: str = "gpt-4o"
    GRAPH_PROPOSAL_MODEL: str = "gpt-4o"
    # The bonus proposal agent is opt-out: flip to false to end after the final gate.
    GRAPH_PROPOSAL_ENABLED: bool = True
    # Didactic: each agent's system prompt is prefixed with a short persona. The
    # persona never replaces the task instructions and cannot change the output
    # shape (the Pydantic ``response_model`` still binds it).
    GRAPH_PERSONAS_ENABLED: bool = True
    # The classifier's complexity → the structure agent's reasoning effort. Data, not
    # a code branch, so the mapping can be tuned without touching the agent.
    GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY: dict[str, str] = {
        "low": "low",
        "medium": "medium",
        "high": "high",
    }

    @field_validator("GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY", mode="before")
    @classmethod
    def _parse_effort_mapping(cls, value):
        """Accept the mapping as a JSON string from ``.env``.

        ``pydantic-settings`` does NOT decode a JSON string into a ``dict`` field, so
        ``GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY={"high":"low"}`` in ``.env`` would
        otherwise raise at startup. Parse it here so the documented knob works.
        """
        import json

        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:  # noqa: TRY003 - startup-time, explicit
                raise ValueError(
                    "GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY must be a JSON object, e.g. "
                    '{"low":"low","medium":"medium","high":"high"}'
                ) from exc
            if not isinstance(parsed, dict):
                raise ValueError("GRAPH_STRUCTURE_EFFORT_BY_COMPLEXITY must be a JSON object")
            return parsed
        return value

    # --- Session 14: the supervisor multi-agent flow (spec 030) -------------- #
    # The router is LLM-driven: the model owns the control flow. The decision space is
    # five Literal options over a short factual digest, so a cheap non-reasoning model
    # is the right tool. ``LLMWrapper.complete_structured`` exposes no temperature, so
    # determinism comes from the constrained schema plus the legality guard.
    SUPERVISOR_ROUTER_MODEL: str = "gpt-4o-mini"
    # Hard ceiling on routing steps: the brake that makes an LLM router safe in a graph
    # with cyclic return edges (four agents plus room for one legitimate re-route).
    SUPERVISOR_MAX_STEPS: int = Field(default=8, ge=2, le=50)
    # Human-review trigger 1: pause below this 0..1 confidence. THE knob of the session.
    SUPERVISOR_CONFIDENCE_THRESHOLD: float = Field(default=0.6, ge=0.0, le=1.0)
    # Human-review trigger 3: pause when fewer than this fraction of components have
    # any precedent at all in the historical corpus.
    SUPERVISOR_MIN_GROUNDED_RATIO: float = Field(default=0.5, ge=0.0, le=1.0)
    # Level 3: false = a denied tool call returns a denial envelope the agent survives
    # (the run completes AND the denial is visible in the trace); true = it raises
    # PrivilegeViolation and fails the run loudly.
    SUPERVISOR_PRIVILEGE_STRICT: bool = False
    # How much of a tool's arguments the audit log echoes. The SHA-256 digest is always
    # logged in full, so a call's identity is provable without dumping a transcript.
    SUPERVISOR_AUDIT_ARGS_PREVIEW_CHARS: int = Field(default=200, ge=16, le=2000)

    # --- Session 15 (Track 0): the S14-live variants -------------------------- #
    # Competition pattern: when true, the estimate step runs a conservative-vs-aggressive
    # competition + a synthesizer instead of a single consolidation. Off by default so
    # the spec-030 reference graph, its router and its tests are byte-for-byte unchanged;
    # the live demo flips it on (build flag / --compete).
    SUPERVISOR_COMPETITION_ENABLED: bool = False
    # How hard the divergence between the two estimators pulls the deterministic
    # confidence down. A wide spread is structural uncertainty the grounding cannot see,
    # so it must be able to trip the HITL gate on its own. Scaled 0..1 by the divergence
    # ratio: penalty = SUPERVISOR_DIVERGENCE_PENALTY * ratio.
    SUPERVISOR_DIVERGENCE_PENALTY: float = Field(default=0.4, ge=0.0, le=1.0)
    # Sandboxing: when true, an irreversible write (save_estimate) is queued after
    # validation, which forces the human gate to pause (the pause authorizes the write)
    # and appends a persistence_agent that executes the write under guard_action. Off by
    # default so the spec-030 flow ends at the gate.
    SUPERVISOR_PERSISTENCE_ENABLED: bool = False

    # --- Session 15 (Track A): the service boundary ---------------------------- #
    # Shared secret for service-to-service calls (Streamlit clients -> API), carried in
    # the ``X-Service-Token`` header and checked by ``app/middleware/service_token.py`` on
    # every route except the health probes and the docs.
    #
    # Empty/None deliberately DISABLES the check, unlike a typical "secure by default"
    # layer. Rationale: this knob sits in front of the whole app, so defaulting it to "on"
    # would break every test and every local `uv run uvicorn` the moment it shipped.
    # Deployments and the manual Docker run set it; the test suite leaves it blank.
    AI_SERVICE_TOKEN: str | None = None

    # Session 7 (extension) — data ingestion: catalog, cleaning, PII, persistence.
    # Paths are resolved from the project root, never from the process working
    # directory: the container runs from /srv/app and a host run may not.
    # DATABASE_URL defaults to SQLite so the test suite and a laptop run need no
    # database; docker-compose overrides it with Postgres for the heavier runs.
    DATABASE_URL: str = (
        f"sqlite:///{(Path(__file__).resolve().parent.parent / 'var' / 'estimator.db').as_posix()}"
    )
    # Where the YAML catalog lives.
    CATALOG_PATH: Path = Path(__file__).resolve().parent.parent / "data" / "catalog" / "catalog.yaml"
    # Root that ``CatalogSource.location`` entries are resolved against.
    INGESTION_DATA_ROOT: Path = Path(__file__).resolve().parent.parent / "data" / "seed"
    # Presidio/spaCy model used for Spanish PII detection.
    PRESIDIO_SPACY_MODEL: str = "es_core_news_md"
    # PII analyzer: "auto" uses Presidio when the spaCy model is installed and
    # degrades to the regex fallback otherwise; "presidio"/"regex" force one.
    PII_ANALYZER_MODE: Literal["auto", "presidio", "regex"] = "auto"
    # Locale used by Faker to generate consistent pseudonyms.
    PSEUDONYM_FAKER_LOCALE: str = "es_ES"
    # HMAC salt for the pseudonym mapping. Rotating it invalidates every prior
    # mapping — that is the GDPR Art. 17 lever. CHANGE IN PRODUCTION.
    PSEUDONYM_HASH_SALT: str = "change-me-in-prod"

    @property
    def llm_api_key(self) -> str | None:
        """Credential for the configured provider.

        DeepSeek is consumed through the OpenAI-compatible API, so the key may be
        provided as DEEPSEEK_API_KEY or, for backwards compatibility, in the
        OPENAI_API_KEY slot.
        """
        if self.LLM_PROVIDER == "deepseek":
            return self.DEEPSEEK_API_KEY or self.OPENAI_API_KEY
        if self.LLM_PROVIDER == "anthropic":
            return self.ANTHROPIC_API_KEY
        return None

    @model_validator(mode="after")
    def validate_api_key_for_provider(self) -> "Settings":
        """Ensure the API key for the selected LLM provider is present."""
        if not self.llm_api_key:
            raise ValueError(
                f"No API key configured for LLM_PROVIDER={self.LLM_PROVIDER!r}. "
                "Set DEEPSEEK_API_KEY (or OPENAI_API_KEY) for 'deepseek', "
                "or ANTHROPIC_API_KEY for 'anthropic'."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings (singleton)."""
    return Settings()
