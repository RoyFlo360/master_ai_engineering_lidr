"""Performance bounds for the agent loop (Session 12).

One ``responses.create`` per turn, not per tool call: a parallel burst of search
calls is one round-trip. This is the property that keeps a multi-component run
affordable, and it is invisible to a correctness test.
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

from app.generation.agentic.agent_loop import run_estimation_agent
from app.generation.agentic.agent_schemas import AgentEstimate, SearchBudgetsArgs

SYSTEM = "s"
FINAL = "f"


def _call(name, call_id, arguments):
    return SimpleNamespace(type="function_call", name=name, call_id=call_id,
                           arguments=json.dumps(arguments))


class _FakeResponses:
    def __init__(self, scripted):
        self._scripted = scripted
        self._i = 0
        self.creates = 0
        self.parses = 0

    async def create(self, **kwargs):
        self.creates += 1
        output = self._scripted[min(self._i, len(self._scripted) - 1)]
        self._i += 1
        return SimpleNamespace(output=output, id=f"r{self._i}")

    async def parse(self, **kwargs):
        self.parses += 1
        return SimpleNamespace(output_parsed=AgentEstimate(
            components=[], total_hours=0, assumptions=[], confidence="low"))


class _Client:
    def __init__(self, responses):
        self.responses = responses


async def _backend(args: SearchBudgetsArgs):
    # One hit: these tests measure the loop's call counts, so the run must reach the
    # final parse (a search with zero items is now refused as out-of-scope).
    return [{"id": 1, "estimated_hours": 100.0}]


def _run(scripted, max_iterations=10):
    fake = _FakeResponses(scripted)
    asyncio.run(run_estimation_agent(
        "t", client=_Client(fake), model="m", system_prompt=SYSTEM,
        final_instruction=FINAL, max_iterations=max_iterations, retrieval_backend=_backend,
    ))
    return fake


def test_four_turn_script_makes_four_creates_and_one_parse() -> None:
    script = [
        [_call("search_budgets", "a", {"query": "x", "filters": None})],
        [_call("search_budgets", "b", {"query": "y", "filters": None})],
        [_call("calculate_estimate", "c", {"components": []})],
        [SimpleNamespace(type="message", content=[])],
    ]
    fake = _run(script)

    assert fake.creates == 4
    assert fake.parses == 1


def test_a_parallel_burst_is_one_create_with_n_outputs() -> None:
    burst = [
        _call("search_budgets", f"c{i}", {"query": f"q{i}", "filters": None})
        for i in range(5)
    ]
    fake = _run([burst, [SimpleNamespace(type="message", content=[])]])

    # turn 1 (burst) + turn 2 (message) = 2 creates for 5 calls.
    assert fake.creates == 2


def test_the_iteration_ceiling_bounds_the_creates() -> None:
    never = [[_call("search_budgets", "c", {"query": "loop", "filters": None})]]
    fake = _run(never, max_iterations=3)

    assert fake.creates <= 3


def test_the_default_max_iterations_is_documented() -> None:
    from app.config import Settings

    assert Settings(_env_file=None, DEEPSEEK_API_KEY="k").AGENT_MAX_ITERATIONS == 10


def test_a_twenty_step_loop_is_fast() -> None:
    steps = [[_call("calculate_estimate", f"c{i}", {"components": []})] for i in range(20)]
    started = time.perf_counter()
    _run(steps)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0
