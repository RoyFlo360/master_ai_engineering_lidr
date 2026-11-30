"""Logfire observability for the graph (Session 13, Level 2).

``configure_logfire`` wires Pydantic Logfire once at startup:

* the per-node ``logfire.span("node: …")`` calls in ``nodes.py`` become one span
  per node inside the request trace;
* ``instrument_fastapi`` gives the HTTP request its root span;
* ``instrument_httpx`` captures the outbound OpenAI / embedding calls the nodes
  make (the SDKs use httpx), so LLM latency shows up in the trace.

It is a **no-op without a token**: ``send_to_logfire="if-token-present"`` means a
run with no ``LOGFIRE_TOKEN`` still executes every span locally but exports
nothing, so the service never depends on Logfire being configured.

The import is local and guarded: this module imports without ``logfire`` installed,
so a test environment or the slim image never fails on it.
"""

from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)

_configured = False


def configure_logfire(app=None) -> bool:
    """Configure Logfire once. Returns ``True`` if configuration succeeded.

    Guarded so a missing package / token / network never breaks startup: a failure
    is logged and swallowed. ``app`` is the FastAPI instance to instrument; pass
    ``None`` to skip FastAPI instrumentation (e.g. from a CLI run).
    """
    global _configured
    if _configured:
        return True
    try:
        import logfire

        from app.config import get_settings

        settings = get_settings()
        logfire.configure(
            service_name=settings.LOGFIRE_SERVICE_NAME,
            send_to_logfire="if-token-present",
            console=False,
        )
        if app is not None:
            logfire.instrument_fastapi(app)
        logfire.instrument_httpx()
        _configured = True
        log.info("logfire_configured", service_name=settings.LOGFIRE_SERVICE_NAME)
        return True
    except Exception as exc:  # noqa: BLE001 — observability must never break startup
        log.warning("logfire_configure_failed", error=str(exc)[:200])
        return False
