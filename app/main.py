from contextlib import AsyncExitStack, asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.embedding_pipeline.router import router as embeddings_router
from app.generation.agentic.router import router as agent_router
from app.generation.rag.estimate_router import router as estimate_router_rag
from app.routers.corpus_index import router as corpus_index_router
from app.routers.estimate_graph import router as estimate_graph_router
from app.routers.runtime_config_router import router as runtime_config_router
from app.generation.rag.retrieval.router import router as retrieval_router
from app.ingestion.startup import validate_catalog_at_startup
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

        app.state.graph = build_graph(MemorySaver())
        app.state.graph_checkpointer = "memory"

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


@app.get("/health")
async def health_check() -> dict:
    """Return service health status."""
    settings = get_settings()
    return {
        "status": "healthy",
        "version": "1.0.0",
        "environment": settings.APP_ENV,
    }
