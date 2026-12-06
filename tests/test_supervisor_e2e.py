"""The supervisor flow end to end over a `MemorySaver` (spec 030, Levels 1–3).

Drives the REAL compiled graph — real router, real privilege checks, real gate, real
reducers — with only the four external dependencies faked (the LLM wrapper, retrieval,
and the two prompt-rendered structured calls). Nothing reaches a provider.

Two scenarios, and they are the session's whole thesis:

* a **grounded** estimate runs unattended and completes;
* an **ungrounded** one stops for a person, and a resume continues it to the end.
"""

from __future__ import annotations

import asyncio

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.config import Settings
from app.domain.graph.schemas import (
    ComponentClassification,
    ComponentEstimate,
    ComponentModel,
    ConsolidatedEstimate,
    RequirementsExtraction,
    SupervisorDecision,
)
from app.domain.graph.supervisor import agents as ag
from app.domain.graph.supervisor.build import build_supervisor_graph

TRANSCRIPT = "z" * 200
LADDER = [
    "requirements_extractor",
    "budget_searcher",
    "estimate_generator",
    "coherence_validator",
    "finish",
]


class _Wrapper:
    """Answers by response_model; the router walks the ladder in order."""

    def __init__(self, *, grounded: bool) -> None:
        self.grounded = grounded
        self.route_calls = 0

    def complete_structured(self, *, system_prompt, user_message, response_model, **kwargs):
        if response_model is SupervisorDecision:
            target = LADDER[min(self.route_calls, len(LADDER) - 1)]
            self.route_calls += 1
            return SupervisorDecision(next_agent=target, reason=f"step {self.route_calls}"), {}
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(requirements=["billing"]), {}
        if response_model is ComponentClassification:
            return (
                ComponentClassification(
                    components=[ComponentModel(name="Billing", category="backend")]
                ),
                {},
            )
        if response_model is ConsolidatedEstimate:
            hours = 40 if self.grounded else None
            return (
                ConsolidatedEstimate(
                    components=[
                        ComponentEstimate(name="Billing", estimated_hours=hours, rationale="m")
                    ],
                    total_hours=hours or 0,
                    confidence="high" if self.grounded else "low",
                    reasoning="grounded" if self.grounded else "no references",
                ),
                {},
            )
        raise AssertionError(f"unexpected {response_model!r}")


def _patch(monkeypatch, *, grounded: bool) -> _Wrapper:
    wrapper = _Wrapper(grounded=grounded)
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k")
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    monkeypatch.setattr(ag, "get_settings", lambda: settings)
    monkeypatch.setattr("app.dependencies.get_llm_wrapper", lambda: wrapper)

    def _backend_factory(*args, **kwargs):
        async def _backend(search_args):
            # ``dispatch_tool`` calls the backend with ONE validated SearchBudgetsArgs.
            assert search_args.query
            if not grounded:
                return []
            return [{"id": 1, "estimated_hours": 40.0, "budget_id": "B-1", "distance": 0.2}]

        return _backend

    monkeypatch.setattr(ag, "make_args_backend", _backend_factory)
    return wrapper


def _run(monkeypatch, *, grounded: bool, resume=None):
    wrapper = _patch(monkeypatch, grounded=grounded)
    graph = build_supervisor_graph(MemorySaver())
    config = {"configurable": {"thread_id": "s14:e1"}}

    async def _flow():
        await graph.ainvoke({"transcript": TRANSCRIPT, "estimation_id": "e1"}, config)
        first = await graph.aget_state(config)
        if resume is None:
            return first, None
        await graph.ainvoke(Command(resume=resume), config)
        return first, await graph.aget_state(config)

    return wrapper, asyncio.run(_flow())


# --------------------------------------------------------------------------- #
# A grounded run completes unattended                                         #
# --------------------------------------------------------------------------- #
def test_a_grounded_estimate_completes_without_pausing(monkeypatch) -> None:
    _wrapper, (final, _) = _run(monkeypatch, grounded=True)

    assert not final.next, "a well-grounded estimate must reach END"
    assert final.values["status"] == "validated"
    assert final.values["confidence"] >= 0.6
    # Every agent acted exactly once, in the ladder order.
    routed = [r["next_agent"] for r in final.values["routing_history"]]
    assert routed == LADDER
    # The audit trail covers every agent, including the tool-free extractor.
    agents_seen = {c["agent"] for c in final.values["agent_contributions"]}
    assert {"requirements_extractor", "budget_searcher", "estimate_generator",
            "coherence_validator"} <= agents_seen
    assert final.values["estimate"]["total_hours"] == 40  # the consolidation fixture's number\n    # The deterministic anchor is the tool's own arithmetic: 40 median x 1.15 = 46.\n    assert final.values["component_anchors"][0]["estimated_hours"] == 46.0


def test_the_extractor_left_no_tool_rows(monkeypatch) -> None:
    _wrapper, (final, _) = _run(monkeypatch, grounded=True)
    extractor_rows = [
        c for c in final.values["agent_contributions"]
        if c["agent"] == "requirements_extractor"
    ]
    assert extractor_rows and all(c["tool"] is None for c in extractor_rows)


# --------------------------------------------------------------------------- #
# An ungrounded run stops for a person, then resumes                          #
# --------------------------------------------------------------------------- #
def test_an_ungrounded_estimate_pauses_for_review(monkeypatch) -> None:
    _wrapper, (paused, _) = _run(monkeypatch, grounded=False)

    assert paused.next == ("human_review_gate",)
    assert paused.interrupts, "the gate must raise an interrupt"
    payload = paused.interrupts[0].value
    assert payload["gate"] == "low_confidence_review"
    assert payload["reasons"], "the reviewer needs to know WHY the run stopped"
    assert payload["threshold"] == 0.6


def test_resuming_with_approve_completes_and_does_not_duplicate_the_trail(monkeypatch) -> None:
    _wrapper, (paused, final) = _run(
        monkeypatch, grounded=False, resume={"decision": "approve", "note": "ok"}
    )

    assert paused.next, "the first leg must pause"
    assert not final.next, "the resume must reach END"
    assert final.values["status"] == "validated"
    # The human's decision is one auditable row, and the trail did not grow duplicates.
    human_rows = [c for c in final.values["agent_contributions"] if c["agent"] == "human"]
    assert len(human_rows) == 1
    digests = [(c["step"], c["agent"], c["action"], c["args_digest"])
               for c in final.values["agent_contributions"]]
    assert len(digests) == len(set(digests)), "the keyed reducer must keep rows unique"


def test_resuming_with_reject_marks_the_run_rejected(monkeypatch) -> None:
    _wrapper, (_paused, final) = _run(
        monkeypatch, grounded=False, resume={"decision": "reject"}
    )
    assert final.values["status"] == "rejected"
    # A rejected estimate is evidence, not garbage.
    assert final.values["estimate"] is not None


def test_no_privilege_violation_on_a_clean_run(monkeypatch) -> None:
    from app.domain.graph.supervisor.state import privilege_violations

    _wrapper, (final, _) = _run(monkeypatch, grounded=True)
    assert privilege_violations(final.values) == []
