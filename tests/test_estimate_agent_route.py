"""Integration tests for ``POST /v1/estimate/agent`` (Session 12).

The route, the request/response models and the status mapping are exercised here
with the loop and the provider faked at the seams. This proves the *contract* a
client depends on without spending a cent.
"""

from __future__ import annotations

import pytest

import app.generation.agentic.router as router_module
from app.generation.agentic.agent_schemas import (
    AgentComponent,
    AgentEstimate,
    AgentRunResult,
    AgentStep,
    AgentTrace,
    AgentUsage,
)

TRANSCRIPT = "We need a mobile banking app with OAuth authentication. " * 4


def _fake_result() -> AgentRunResult:
    return AgentRunResult(
        estimate=AgentEstimate(
            components=[AgentComponent(name="Auth", estimated_hours=230.0, rationale="median")],
            total_hours=230.0,
            assumptions=["Rails"],
            confidence="medium",
        ),
        trace=AgentTrace(steps=[AgentStep(step=1, tool="search_budgets",
                                          tool_args={"query": "auth"}, observation="1 item")]),
        iterations=2,
        stopped_reason="completed",
        usage=AgentUsage(tokens_in=1000, tokens_out=500, cost_usd=0.0),
    )


@pytest.fixture
def agent_route(monkeypatch):
    """Point the route at a fake client and a fake loop; return the captured calls."""

    async def _fake_run(transcript, **kwargs):
        return _fake_result()

    monkeypatch.setattr(router_module, "get_async_openai_client", lambda: object())
    monkeypatch.setattr(router_module, "run_estimation_agent", _fake_run)
    return router_module


def test_success_returns_the_full_response_shape(client, agent_route) -> None:
    response = client.post("/v1/estimate/agent", json={"transcript": TRANSCRIPT})

    assert response.status_code == 200
    body = response.json()
    assert body["estimate"]["total_hours"] == 230.0
    assert body["trace"]["steps"][0]["tool"] == "search_budgets"
    assert body["iterations"] == 2
    assert body["stopped_reason"] == "completed"


def test_the_response_prices_the_usage(client, agent_route) -> None:
    body = client.post("/v1/estimate/agent", json={"transcript": TRANSCRIPT}).json()

    # 1000 * 0.25 + 500 * 2.00 per 1M = 0.00125
    assert body["usage"]["cost_usd"] == pytest.approx(0.00125)


def test_without_a_key_the_route_is_a_503(monkeypatch, client) -> None:
    monkeypatch.setattr(router_module, "get_async_openai_client", lambda: None)

    response = client.post("/v1/estimate/agent", json={"transcript": TRANSCRIPT})

    assert response.status_code == 503
    assert "api key" in response.json()["detail"].lower()


def test_a_provider_failure_is_a_502_with_a_generic_body(monkeypatch, client) -> None:
    async def _boom(transcript, **kwargs):
        raise RuntimeError("SECRET provider detail 12345")

    monkeypatch.setattr(router_module, "get_async_openai_client", lambda: object())
    monkeypatch.setattr(router_module, "run_estimation_agent", _boom)

    response = client.post("/v1/estimate/agent", json={"transcript": TRANSCRIPT})

    assert response.status_code == 502
    assert "SECRET" not in response.text


def test_the_openapi_schema_declares_the_response_model(client) -> None:
    spec = client.get("/openapi.json").json()
    operation = spec["paths"]["/v1/estimate/agent"]["post"]

    ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("AgentEstimateResponse")


def test_a_refusal_is_a_200_with_no_estimate_and_the_reason(
    client, monkeypatch
) -> None:
    """Out of scope is an answer, not a transport error.

    A 4xx here would make the client parse a FastAPI detail body for a decision the
    agent made; ``stopped_reason`` plus ``message`` carries it instead.
    """
    async def _refuses(transcript, **kwargs):
        return AgentRunResult(
            estimate=None,
            trace=AgentTrace(),
            iterations=1,
            stopped_reason="out_of_scope",
            usage=AgentUsage(tokens_in=856, tokens_out=640, cost_usd=0.0),
            message="This transcript was not treated as a software project.",
        )

    monkeypatch.setattr(router_module, "get_async_openai_client", lambda: object())
    monkeypatch.setattr(router_module, "run_estimation_agent", _refuses)

    response = client.post("/v1/estimate/agent", json={"transcript": TRANSCRIPT})

    assert response.status_code == 200
    body = response.json()
    assert body["estimate"] is None
    assert body["stopped_reason"] == "out_of_scope"
    assert "software project" in body["message"]
    assert body["trace"]["steps"] == []
