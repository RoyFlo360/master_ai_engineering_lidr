from contextlib import AsyncExitStack, asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.embedding_pipeline.router import router as embeddings_router
from app.generation.agentic.router import router as agent_router
from app.generation.rag.estimate_router import router as estimate_router_rag
from app.middleware.service_token import service_token_middleware
from app.routers.corpus_index import router as corpus_index_router
from app.routers.estimate_graph import router as estimate_graph_router
from app.routers.estimate_graph_live import router as estimate_graph_live_router
from app.routers.estimate_supervisor import router as estimate_supervisor_router
from app.routers.runtime_config_router import router as runtime_config_router
from app.generation.rag.retrieval.router import router as retrieval_router
from app.ingestion.startup import validate_catalog_at_startup
from app.health import router as health_router
from app.routers import estimations, ingestion, sessions


def configure_logging() -> None:
    """Set up structlog: JSON in production, human-readable in development."""
    settings = get_settings()

    if settings.APP_ENV == "production":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    configure_logging()
    log = structlog.get_logger()
    settings = get_settings()
    # A malformed catalog aborts a production boot and is logged elsewhere
    # (spec 011, Q17). The router still raises on first use, so a development
    # typo is delayed, never silent.
    validate_catalog_at_startup(settings)

    # Session 13: configure Logfire (no-op without a token, never breaks startup)
    # and build the estimation graph. The graph holds a Postgres checkpointer for
    # the app's lifetime via an AsyncExitStack; a failure here — SQLite default or
    # an unreachable Postgres — falls back to a MemorySaver, labelled so a
    # non-resumable run is never silent. The endpoint reads app.state.graph.
    from app.domain.graph.build import build_graph
    from app.domain.graph.observability import configure_logfire

    configure_logfire(app)
    app.state._graph_stack = AsyncExitStack()
    app.state.graph = None
    app.state.graph_checkpointer = "none"
    checkpointer = None
    try:
        from app.domain.graph.checkpointer import is_postgres, open_checkpointer

        if not is_postgres(settings.DATABASE_URL):
            raise RuntimeError("DATABASE_URL is not Postgres; using MemorySaver")
        checkpointer = await app.state._graph_stack.enter_async_context(open_checkpointer())
        app.state.graph = build_graph(checkpointer)
        app.state.graph_checkpointer = "postgres"
        log.info("graph_ready", checkpointer="postgres")
    except Exception as exc:  # noqa: BLE001 — the graph is optional infrastructure
        log.warning("graph_init_fallback", reason=str(exc)[:200])
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()
        app.state.graph = build_graph(checkpointer)
        app.state.graph_checkpointer = "memory"

    # Session 13 live: a SECOND graph beside the pre-work one, over the same state and
    # the same checkpointer. Built in its own try so a live-only failure cannot take
    # ``POST /v1/estimate/graph`` down with it (and vice versa).
    app.state.live_graph = None
    try:
        from app.domain.graph.build_live import build_live_graph

        app.state.live_graph = build_live_graph(checkpointer)
        log.info("live_graph_ready")
    except Exception as exc:  # noqa: BLE001
        log.error("live_graph_init_failed", error=str(exc)[:200])

    # Session 14: the SUPERVISOR graph — a hand-built router over four least-privilege
    # agents, with a confidence-triggered human gate. It shares the same checkpointer and
    # namespaces its thread ids ``s14:`` so it cannot collide with the live flow. Built in
    # its own try: a supervisor-only failure must not take the other graphs down.
    app.state.supervisor_graph = None
    try:
        from app.domain.graph.supervisor.build import build_supervisor_graph

        app.state.supervisor_graph = build_supervisor_graph(
            checkpointer,
            competitive=settings.SUPERVISOR_COMPETITION_ENABLED,
            sandboxed=settings.SUPERVISOR_PERSISTENCE_ENABLED,
        )
        log.info(
            "supervisor_graph_ready",
            competitive=settings.SUPERVISOR_COMPETITION_ENABLED,
            sandboxed=settings.SUPERVISOR_PERSISTENCE_ENABLED,
        )
    except Exception as exc:  # noqa: BLE001
        log.error("supervisor_graph_init_failed", error=str(exc)[:200])

    log.info("application_started", environment=settings.APP_ENV, checkpointer=app.state.graph_checkpointer)
    yield
    await app.state._graph_stack.aclose()
    log.info("application_shutdown")


app = FastAPI(
    title="Software Estimation CAG Service",
    description="AI estimation service using Cache Augmented Generation architecture",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Session 15 (Track A): the shared-secret guard over every route. Registered AFTER CORS
# because Starlette runs middleware in REVERSE registration order — so the token check
# runs after CORS (preflight is exempt inside the middleware anyway) and before any
# router. A blank AI_SERVICE_TOKEN disables it; see app/middleware/service_token.py.
app.middleware("http")(service_token_middleware)

app.include_router(estimations.router)
app.include_router(sessions.router)
app.include_router(embeddings_router)
app.include_router(retrieval_router)
app.include_router(estimate_router_rag)
app.include_router(ingestion.router)
app.include_router(agent_router)
app.include_router(corpus_index_router)
app.include_router(runtime_config_router)
app.include_router(estimate_graph_router)
# Session 13 live — the multi-agent flow at /v1/estimate/graph/live (additive).
app.include_router(estimate_graph_live_router)
# Session 14 — the supervisor multi-agent flow at /v1/estimate/supervisor (additive).
app.include_router(estimate_supervisor_router)
# Session 15 — the liveness and readiness probes. Declared in their own module because
# `/health/ready` actually touches dependencies; `/health` shares the router so the two
# probes sit beside each other and the exemption list has one source of truth.
app.include_router(health_router)
