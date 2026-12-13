"""Cross-cutting HTTP middleware (spec 031).

`service_token.py` — the shared-secret guard that sits in front of the whole application.
Keeping it in its own package (rather than `app/services/` or `app/routers/`) reflects that
it is neither a business service nor a route: it is a layer every route passes through.
"""
