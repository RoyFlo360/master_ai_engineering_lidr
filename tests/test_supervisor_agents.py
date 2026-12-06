"""The four specialist agents — pure `state -> partial update` (spec 030, Level 1).

Each agent's dependencies are reached through MODULE-LEVEL imports (`dispatch_tool`,
`get_llm_wrapper`), so a test monkeypatches those symbols and the node runs network-free.
The assertions are about the CONTRACT: which keys a body writes, the shape it writes,
and that a component with no analogue is flagged rather than costed at zero.
"""

from __future__ import annotations

import asyncio

from app.config import Settings
from app.domain.graph.schemas import (
    ComponentEstimate,
    ComponentClassification,
    ComponentModel,
    ConsolidatedEstimate,
    RequirementsExtraction,
)
from app.domain.graph.supervisor import agents as ag


def _settings(monkeypatch, **kwargs):
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", **kwargs)
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    monkeypatch.setattr(ag, "get_settings", lambda: settings)
    return settings


class _Wrapper:
    def __init__(self) -> None:
        self.calls: list[type] = []

    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        self.calls.append(response_model)
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(requirements=["billing backend", "invoice pdf"]), {}
        if response_model is ComponentClassification:
            return (
                ComponentClassification(
                    components=[
                        ComponentModel(name="Billing", category="backend"),
                        ComponentModel(name="QKD HSM", category="integration"),
                    ]
                ),
                {},
            )
        if response_model is ConsolidatedEstimate:
            return (
                ConsolidatedEstimate(
                    components=[
                        ComponentEstimate(name="Billing", estimated_hours=40, rationale="median"),
                        ComponentEstimate(name="QKD HSM", estimated_hours=None, rationale="no refs"),
                    ],
                    total_hours=40,
                    confidence="medium",
                    reasoning="one grounded, one not",
                ),
                {},
            )
        raise AssertionError(f"unexpected response_model {response_model!r}")


def _patch_wrapper(monkeypatch) -> _Wrapper:
    wrapper = _Wrapper()
    _settings(monkeypatch)
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: wrapper)
    return wrapper


# --------------------------------------------------------------------------- #
# requirements_extractor — no business tools                                  #
# --------------------------------------------------------------------------- #
def test_the_extractor_writes_requirements_and_components_with_no_tool_call(monkeypatch) -> None:
    wrapper = _patch_wrapper(monkeypatch)
    update = asyncio.run(ag.requirements_extractor({"transcript": "T" * 200, "estimation_id": "e1"}))

    assert update["requirements"] == ["billing backend", "invoice pdf"]
    assert [c["name"] for c in update["components"]] == ["Billing", "QKD HSM"]
    # Two model-only audit rows: extract, then classify. Both tool=None.
    assert [c["action"] for c in update["agent_contributions"]] == [
        "extract_requirements",
        "classify_components",
    ]
    assert all(c["tool"] is None for c in update["agent_contributions"])
    assert wrapper.calls == [RequirementsExtraction, ComponentClassification]


def test_the_extractor_never_touches_the_dispatcher(monkeypatch) -> None:
    _patch_wrapper(monkeypatch)

    async def _boom(*a, **k):  # pragma: no cover - must not be called
        raise AssertionError("the extractor must not dispatch a tool")

    monkeypatch.setattr(ag, "guarded_dispatch", _boom)
    update = asyncio.run(ag.requirements_extractor({"transcript": "T" * 200}))
    assert update["components"]


# --------------------------------------------------------------------------- #
# budget_searcher — search_budgets only                                       #
# --------------------------------------------------------------------------- #
def test_the_budget_searcher_searches_once_per_component_and_audits_each(monkeypatch) -> None:
    _settings(monkeypatch)
    seen: list[tuple] = []

    async def _fake_dispatch(agent, tool, args, **kwargs):
        seen.append((agent, tool, args["query"]))
        return (
            {"items": [{"estimated_hours": 40.0, "budget_id": "B-1", "distance": 0.2}], "summary": "1"},
            {
                "step": kwargs["step"],
                "agent": agent,
                "action": f"tool:{tool}",
                "tool": tool,
                "outcome": "ok",
                "summary": "1",
                "args_digest": "d",
                "duration_ms": 1,
            },
        )

    monkeypatch.setattr(ag, "guarded_dispatch", _fake_dispatch)
    state = {
        "estimation_id": "e1",
        "supervisor_steps": 0,
        "components": [
            {"name": "Billing", "category": "backend"},
            {"name": "Search", "category": "backend"},
        ],
    }
    update = asyncio.run(ag.budget_searcher(state))

    assert [q for _a, _t, q in seen] == ["Billing (backend)", "Search (backend)"]
    assert {m["component"] for m in update["budget_matches"]} == {"Billing", "Search"}
    assert len(update["agent_contributions"]) == 2


def test_a_failed_search_is_soft_and_lands_in_errors(monkeypatch) -> None:
    _settings(monkeypatch)

    async def _fake_dispatch(agent, tool, args, **kwargs):
        return (
            {"ok": False, "error": "RetrievalUnavailable", "summary": "store down"},
            {"step": 0, "agent": agent, "action": "tool:search_budgets", "tool": tool,
             "outcome": "error", "summary": "store down", "args_digest": "d", "duration_ms": 1},
        )

    monkeypatch.setattr(ag, "guarded_dispatch", _fake_dispatch)
    state = {"components": [{"name": "Billing", "category": "backend"}], "supervisor_steps": 0}
    update = asyncio.run(ag.budget_searcher(state))
    assert update["budget_matches"] == []
    assert "Billing" in update["errors"][0]


# --------------------------------------------------------------------------- #
# estimate_generator — calculate_estimate + one consolidation call            #
# --------------------------------------------------------------------------- #
def test_the_generator_anchors_each_component_then_consolidates(monkeypatch) -> None:
    wrapper = _patch_wrapper(monkeypatch)
    calls: list[tuple] = []

    async def _fake_dispatch(agent, tool, args, **kwargs):
        calls.append((tool, args))
        return (
            {"components": [{"name": args["components"][0]["name"], "estimated_hours": 40.0,
                             "unbudgeted": False}],
             "total_hours": 40.0, "summary": "total=40h"},
            {"step": 0, "agent": agent, "action": f"tool:{tool}", "tool": tool, "outcome": "ok",
             "summary": "total=40h", "args_digest": "d", "duration_ms": 1},
        )

    monkeypatch.setattr(ag, "guarded_dispatch", _fake_dispatch)
    state = {
        "estimation_id": "e1",
        "supervisor_steps": 0,
        "components": [{"name": "Billing", "category": "backend"}],
        "budget_matches": [
            {"component": "Billing", "reference_budget_id": "B-1", "amount": 40.0, "distance": 0.2}
        ],
    }
    update = asyncio.run(ag.estimate_generator(state))

    assert calls[0][0] == "calculate_estimate"
    assert calls[0][1]["components"][0]["reference_amounts"] == [40.0]
    assert update["component_anchors"][0]["estimated_hours"] == 40.0
    assert update["estimate"]["total_hours"] == 40


def test_the_generator_flags_a_component_with_no_analogue(monkeypatch) -> None:
    _patch_wrapper(monkeypatch)

    async def _fake_dispatch(agent, tool, args, **kwargs):
        return (
            {"components": [{"name": "QKD HSM", "estimated_hours": 0.0, "unbudgeted": True}],
             "total_hours": 0.0, "summary": "unbudgeted"},
            {"step": 0, "agent": agent, "action": f"tool:{tool}", "tool": tool, "outcome": "ok",
             "summary": "unbudgeted", "args_digest": "d", "duration_ms": 1},
        )

    monkeypatch.setattr(ag, "guarded_dispatch", _fake_dispatch)
    state = {
        "supervisor_steps": 0,
        "components": [{"name": "QKD HSM", "category": "integration"}],
        "budget_matches": [],
    }
    update = asyncio.run(ag.estimate_generator(state))
    anchor = update["component_anchors"][0]
    assert anchor["has_match"] is False


# --------------------------------------------------------------------------- #
# coherence_validator — validate_estimate + deterministic confidence          #
# --------------------------------------------------------------------------- #
def test_the_confidence_score_is_base_times_ratio_minus_issues() -> None:
    # medium 0.6 * 0.5 ratio - 0.1 * 1 issue = 0.2
    assert ag._confidence_score({"confidence": "medium"}, ["one issue"], 1, 2) == 0.2
    # high 0.9 * 1.0 - 0 = 0.9
    assert ag._confidence_score({"confidence": "high"}, [], 3, 3) == 0.9
    # clamped at 0
    assert ag._confidence_score({"confidence": "low"}, ["a", "b", "c", "d"], 0, 4) == 0.0


def test_the_validator_publishes_facts_not_the_verdict(monkeypatch) -> None:
    _settings(monkeypatch)

    async def _fake_dispatch(agent, tool, args, **kwargs):
        return (
            {"ok": True, "issues": [], "summary": "passed"},
            {"step": 0, "agent": agent, "action": "tool:validate_estimate", "tool": tool,
             "outcome": "ok", "summary": "passed", "args_digest": "d", "duration_ms": 1},
        )

    monkeypatch.setattr(ag, "guarded_dispatch", _fake_dispatch)
    state = {
        "supervisor_steps": 0,
        "components": [{"name": "Billing", "category": "backend"}],
        "budget_matches": [
            {"component": "Billing", "reference_budget_id": "B-1", "amount": 40.0, "distance": 0.2}
        ],
        "estimate": {
            "components": [{"name": "Billing", "estimated_hours": 40}],
            "total_hours": 40,
            "confidence": "high",
        },
    }
    update = asyncio.run(ag.coherence_validator(state))
    assert update["validation"] == {"ok": True, "issues": [], "summary": "passed"}
    assert update["grounded_components"] == 1
    assert update["out_of_range"] is False
    assert update["confidence"] == 0.9
    assert update["status"] == "validated"


def test_the_validator_flags_an_out_of_range_estimate(monkeypatch) -> None:
    _settings(monkeypatch)

    async def _fake_dispatch(agent, tool, args, **kwargs):
        return ({"ok": False, "issues": ["range"], "summary": "1 issue"},
                {"step": 0, "agent": agent, "action": "tool:validate_estimate", "tool": tool,
                 "outcome": "ok", "summary": "1 issue", "args_digest": "d", "duration_ms": 1})

    monkeypatch.setattr(ag, "guarded_dispatch", _fake_dispatch)
    state = {
        "supervisor_steps": 0,
        "components": [{"name": "Billing", "category": "backend"}],
        "budget_matches": [
            {"component": "Billing", "reference_budget_id": "B-1", "amount": 10.0, "distance": 0.2}
        ],
        "estimate": {
            "components": [{"name": "Billing", "estimated_hours": 500}],
            "total_hours": 500,
            "confidence": "medium",
        },
    }
    update = asyncio.run(ag.coherence_validator(state))
    assert update["out_of_range"] is True
    assert update["status"] == "needs_review"
    assert update["confidence"] < 0.6
