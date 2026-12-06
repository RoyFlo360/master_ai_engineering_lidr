"""The hand-built supervisor router (spec 030, Level 1).

The model chooses the next specialist; three deterministic brakes decide whether that
choice survives. This file pins each brake on its own, because each one is the difference
between "an LLM in a graph" and "an LLM in a graph that cannot spin forever or walk off a
cliff when the provider is down".
"""

from __future__ import annotations

import asyncio

import pytest

from app.config import Settings
from app.domain.graph.schemas import SupervisorDecision
from app.domain.graph.supervisor import supervisor as sup


def _settings(monkeypatch, **kwargs):
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", **kwargs)
    monkeypatch.setattr(sup, "get_settings", lambda: settings)
    return settings


class _Router:
    def __init__(self, target: str = "finish", reason: str = "model says so") -> None:
        self.target = target
        self.reason = reason
        self.calls: list[str] = []

    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        self.calls.append(user_message)
        return SupervisorDecision(next_agent=self.target, reason=self.reason), {}


def _patch_router(monkeypatch, router) -> None:
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: router)


def _state(**overrides):
    base = {"transcript": "T" * 200, "estimation_id": "e1", "supervisor_steps": 0}
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- #
# Brake 3 first: the deterministic ladder, which must work with NO model       #
# --------------------------------------------------------------------------- #
def test_the_ladder_walks_the_dependency_order(monkeypatch) -> None:
    """Each rung becomes reachable only once the ones before it have acted."""
    _settings(monkeypatch)
    comps = [{"name": "A", "category": "backend"}]
    ran: list[dict] = []

    def after(agent: str) -> None:
        ran.append({"step": len(ran), "next_agent": agent})

    assert sup._fallback_next(_state()) == "requirements_extractor"
    # Components alone are not enough: the extractor has not acted, so it stays first.
    assert sup._fallback_next(_state(components=comps)) == "requirements_extractor"

    after("requirements_extractor")
    assert sup._fallback_next(_state(components=comps, routing_history=list(ran))) == (
        "budget_searcher"
    )

    after("budget_searcher")
    assert sup._fallback_next(
        _state(components=comps, routing_history=list(ran))
    ) == "estimate_generator"

    after("estimate_generator")
    assert sup._fallback_next(
        _state(components=comps, estimate={"total_hours": 10}, routing_history=list(ran))
    ) == "coherence_validator"

    after("coherence_validator")
    assert sup._fallback_next(
        _state(components=comps, estimate={"total_hours": 10}, routing_history=list(ran))
    ) == "finish"

def test_legality_rejects_unmet_preconditions(monkeypatch) -> None:
    _settings(monkeypatch)
    # No components yet → the searcher cannot run.
    assert sup._is_legal("budget_searcher", _state()) is False
    # No estimate yet → the validator cannot run.
    assert sup._is_legal("coherence_validator", _state()) is False
    # No transcript → the extractor cannot run.
    assert sup._is_legal("requirements_extractor", _state(transcript="")) is False


def test_legality_rejects_an_agent_that_already_acted(monkeypatch) -> None:
    _settings(monkeypatch)
    state = _state(
        components=[{"name": "A", "category": "backend"}],
        routing_history=[{"step": 0, "next_agent": "budget_searcher"}],
    )
    assert sup._is_legal("budget_searcher", state) is False


def test_an_empty_search_result_does_not_loop_the_router(monkeypatch) -> None:
    """'Already acted' is read from routing_history, not from a non-empty output.

    A budget search that legitimately finds nothing leaves `budget_matches` empty. If
    legality were keyed on the OUTPUT, the searcher would look 'not done yet' and be
    re-routed forever — the exact loop the step budget exists to catch, arriving by
    accident.
    """
    _settings(monkeypatch)
    state = _state(
        components=[{"name": "QKD HSM", "category": "integration"}],
        budget_matches=[],  # searched, found nothing
        routing_history=[{"step": 0, "next_agent": "budget_searcher"}],
    )
    assert sup._is_legal("budget_searcher", state) is False
    assert sup._is_legal("estimate_generator", state) is True


def test_finishing_is_always_legal(monkeypatch) -> None:
    _settings(monkeypatch)
    assert sup._is_legal("finish", _state()) is True


# --------------------------------------------------------------------------- #
# The model's choice, when it is legal                                        #
# --------------------------------------------------------------------------- #
def test_the_model_choice_is_recorded_in_the_state(monkeypatch) -> None:
    _settings(monkeypatch)
    router = _Router(target="requirements_extractor", reason="transcript not yet read")
    _patch_router(monkeypatch, router)

    command = asyncio.run(sup.supervisor(_state()))

    assert command.goto == "requirements_extractor"
    row = command.update["routing_history"][0]
    assert row == {
        "step": 0,
        "next_agent": "requirements_extractor",
        "reason": "transcript not yet read",
        "source": "llm",
        "decision_confidence": "medium",
    }
    assert command.update["supervisor_steps"] == 1
    assert len(router.calls) == 1
    # The digest names what exists, not the conversation.
    assert "Estimation state so far" in router.calls[0]


def test_finish_routes_to_the_gate_not_to_end(monkeypatch) -> None:
    _settings(monkeypatch)
    _patch_router(monkeypatch, _Router(target="finish"))
    command = asyncio.run(
        sup.supervisor(_state(estimate={"total_hours": 10}, components=[{"name": "A", "category": "b"}]))
    )
    assert command.goto == "human_review_gate"


def test_an_illegal_model_choice_is_overridden(monkeypatch) -> None:
    _settings(monkeypatch)
    # The searcher is illegal with no components; the fallback is the extractor.
    _patch_router(monkeypatch, _Router(target="budget_searcher"))
    command = asyncio.run(sup.supervisor(_state()))

    assert command.goto == "requirements_extractor"
    row = command.update["routing_history"][0]
    assert row["source"] == "fallback"
    assert "not legal" in row["reason"]


def test_a_router_outage_falls_back_and_the_graph_still_moves(monkeypatch) -> None:
    _settings(monkeypatch)

    def _boom():
        raise RuntimeError("provider down")

    monkeypatch.setattr("app.dependencies.get_llm_wrapper", _boom)
    command = asyncio.run(sup.supervisor(_state()))

    assert command.goto == "requirements_extractor"
    assert command.update["routing_history"][0]["source"] == "fallback"


def test_the_step_budget_forces_a_finish(monkeypatch) -> None:
    _settings(monkeypatch, SUPERVISOR_MAX_STEPS=3)
    router = _Router(target="requirements_extractor")
    _patch_router(monkeypatch, router)

    command = asyncio.run(sup.supervisor(_state(supervisor_steps=3)))

    assert command.goto == "human_review_gate"
    row = command.update["routing_history"][0]
    assert row["source"] == "limit"
    assert row["next_agent"] == "finish"
    assert router.calls == [], "the budget must short-circuit before the model is asked"
