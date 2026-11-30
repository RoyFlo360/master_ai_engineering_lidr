"""The two-phase agent entry points (spec 025).

Gray box: a scripted fake Responses client asserts the wire contract — the
structure parse, the recovery loop's chained ``function_call_output`` echo, and the
``max_iterations`` safeguard. No network, no ``openai`` import.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from app.generation.agentic.agent_loop import (
    run_structure_agent,
    run_task_hours_recovery_agent,
)
from app.generation.agentic.agent_schemas import AgentStructure, AgentTaskRef
from app.generation.rag.task_hours import distance_weighted_consensus


class _Parsed:
    def __init__(self, structure):
        self.output_parsed = structure


class _FakeStructureClient:
    def __init__(self, structure):
        self._structure = structure
        self.calls: list[dict] = []

    @property
    def responses(self):
        return self

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        return _Parsed(self._structure)


def test_structure_agent_parses_with_no_tools() -> None:
    structure = AgentStructure(
        modules=[{"name": "Billing", "tasks": [{"name": "Invoice PDF"}]}],
        confidence="medium",
        reasoning="split by module",
    )
    client = _FakeStructureClient(structure)
    result, trace = asyncio.run(
        run_structure_agent("brief", client=client, model="gpt-4o")
    )
    assert result.modules[0].name == "Billing"
    assert trace.steps == []
    assert client.calls[0]["text_format"] is AgentStructure


class _FnCall:
    type = "function_call"

    def __init__(self, name, arguments, call_id="c1"):
        self.name = name
        self.arguments = arguments
        self.call_id = call_id


class _Resp:
    def __init__(self, output, rid="r1"):
        self.output = output
        self.id = rid
        self.usage = None


class _FakeRecoveryClient:
    def __init__(self, scripted):
        self._scripted = list(scripted)
        self.calls: list[dict] = []

    @property
    def responses(self):
        return self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._scripted.pop(0)


def _derive_call():
    args = json.dumps(
        {
            "module": "Billing",
            "task": "Invoice PDF",
            "neighbors": [
                {"estimated_hours": 40, "distance": 0.1, "source_id": 1, "budget_id": "B"}
            ],
        }
    )
    return _Resp([_FnCall("derive_task_hours", args)])


def _flagged():
    return [AgentTaskRef(module="Billing", task="Invoice PDF", reason="no match")]


def test_recovery_loop_collects_a_derivation_and_stops() -> None:
    client = _FakeRecoveryClient([_derive_call(), _Resp([], rid="r2")])
    run = asyncio.run(
        run_task_hours_recovery_agent(
            _flagged(),
            client=client,
            model="gpt-4o",
            consensus_fn=distance_weighted_consensus,
        )
    )
    assert run.stopped_reason == "completed"
    assert len(run.derivations) == 1
    assert run.derivations[0].estimated_hours == 40
    # The chained call echoes a function_call_output with the same call_id.
    chained = client.calls[1]
    assert chained["input"][0]["type"] == "function_call_output"
    assert chained["input"][0]["call_id"] == "c1"


def test_recovery_loop_respects_max_iterations() -> None:
    client = _FakeRecoveryClient([_derive_call(), _derive_call()])
    run = asyncio.run(
        run_task_hours_recovery_agent(
            _flagged(),
            client=client,
            model="gpt-4o",
            max_iterations=1,
            consensus_fn=distance_weighted_consensus,
        )
    )
    assert run.stopped_reason == "max_iterations"
