from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.embedding_pipeline.router import router as embeddings_router
from app.generation.agentic.router import router as agent_router
from app.generation.rag.estimate_router import router as estimate_router_rag
from app.routers.corpus_index import router as corpus_index_router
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
    log.info("application_started", environment=settings.APP_ENV)
    yield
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


@app.get("/health")
async def health_check() -> dict:
    """Return service health status."""
    settings = get_settings()
    return {
        "status": "healthy",
        "version": "1.0.0",
        "environment": settings.APP_ENV,
    }
