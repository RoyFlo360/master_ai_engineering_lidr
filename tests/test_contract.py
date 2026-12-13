"""The cross-layer contract (spec 031, Track B3).

Asserts that every route the Streamlit clients call actually exists in the API's OpenAPI
document, with the right verb. Why this is a *contract* test and not just another unit test:
the two layers are deployed independently. Nothing stops someone renaming an endpoint in the
API, keeping its own suite green, and only discovering at runtime that a tab now 404s. This
closes that gap in CI, cheaply and without network — it imports the FastAPI app and reads
the schema it generates from the very same Pydantic models that serve the traffic.

It also verifies the probes stay unauthenticated: if ``/health`` ever fell behind the
service token, every container would report unhealthy and compose would refuse to start the
stack.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT = REPO_ROOT / "docs" / "contract" / "streamlit-consumed-routes.json"


def _load_contract() -> dict:
    assert CONTRACT.is_file(), f"missing contract artifact: {CONTRACT}"
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def _openapi() -> dict:
    from app.main import app

    return app.openapi()


# --------------------------------------------------------------------------- #
# The artifact itself                                                        #
# --------------------------------------------------------------------------- #
def test_the_contract_artifact_is_present_and_non_empty() -> None:
    contract = _load_contract()
    assert contract["routes"], "the contract must list at least one route"


def test_every_route_entry_has_a_client_method_and_path() -> None:
    for route in _load_contract()["routes"]:
        assert route["client"], route
        assert route["method"] in {"get", "post", "put", "delete"}, route
        assert route["path"].startswith("/"), route


def test_the_contract_covers_the_supervisor_and_graph_flows() -> None:
    """A manifest that silently forgets a whole flow is worse than none."""
    paths = {route["path"] for route in _load_contract()["routes"]}
    for expected in (
        "/v1/estimate/supervisor",
        "/v1/estimate/supervisor/{estimation_id}/resume",
        "/v1/estimate/graph",
        "/v1/estimate/graph/live",
        "/v1/estimate/agent",
        "/v1/estimate/from-transcript",
    ):
        assert expected in paths, expected


# --------------------------------------------------------------------------- #
# The contract against the live schema                                       #
# --------------------------------------------------------------------------- #
def test_every_route_the_clients_call_exists() -> None:
    schema = _openapi()
    paths = schema.get("paths", {})
    failures: list[str] = []
    for route in _load_contract()["routes"]:
        path, method = route["path"], route["method"]
        if path not in paths:
            failures.append(f"{route['client']}: {method.upper()} {path} — path absent")
        elif method not in paths[path]:
            failures.append(f"{route['client']}: {method.upper()} {path} — verb absent")
    assert not failures, "\n".join(failures)


def test_the_contract_has_no_duplicate_entries() -> None:
    seen = [(r["path"], r["method"]) for r in _load_contract()["routes"]]
    assert len(seen) == len(set(seen))


# --------------------------------------------------------------------------- #
# The probes never require the token                                         #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("path", ["/health", "/health/ready"])
def test_probes_never_require_the_service_token(path: str) -> None:
    from app.middleware.service_token import EXEMPT_PATHS

    assert path in EXEMPT_PATHS
    assert path in _openapi()["paths"]
