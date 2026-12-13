"""The service-token header for the Streamlit clients (spec 031, Track A3).

One tiny seam, imported by every client module, instead of eight copies of the same three
lines. It reads ``AI_SERVICE_TOKEN`` from the environment the same way the clients read
``ESTIMATOR_API_BASE_URL`` — via ``getenv``, **not** ``Settings`` (gotcha 7: the Streamlit
apps are not ``Settings`` consumers, and importing the settings graph into a page would drag
in pydantic validation and the ``.env`` machinery).

Two properties that matter:

* **Read at CALL time, not import time.** A test (or a container with a late env) can change
  the token without reloading eight modules. Reading once at import made the client tests
  need ``importlib.reload``, which is fragile in a page that also imports Streamlit.
* **A blank token yields NO header.** Local runs and the suite stay unauthenticated; the
  header appears exactly when a token is configured, matching the middleware's "blank
  disables the guard" rule.
"""

from __future__ import annotations

from os import getenv

SERVICE_TOKEN_HEADER = "X-Service-Token"
SERVICE_TOKEN_ENV = "AI_SERVICE_TOKEN"


def service_auth_headers() -> dict[str, str]:
    """The ``X-Service-Token`` header, or an empty dict when no token is configured."""
    token = getenv(SERVICE_TOKEN_ENV, "")
    return {SERVICE_TOKEN_HEADER: token} if token else {}
