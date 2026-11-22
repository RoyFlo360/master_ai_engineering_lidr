"""Bookkeeping-level tests for the Session-12 internals (mutation-gate driven).

These pin the parts the behavioural tests pass through without observing: the
usage accumulation, the exact iteration count, the judge's request shape, and the
inclusive bounds in ``validate_estimate``. Each assertion here was chosen because a
surviving mutant pointed at it.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

import app.generation.agentic.agent_tools as tools
from app.generation.agentic.agent_loop import (
    _function_calls,
    _reasoning_summary,
    _usage_of,
    run_estimation_agent,
)
from app.generation.agentic.agent_schemas import (
    AgentComponent,
    AgentEstimate,
    AgentStep,
    AgentTrace,
    SearchBudgetsArgs,
)
from app.generation.rag.quality.hallucination import gate_line
from app.generation.rag.schemas import (
    EstimatedModule,
    EstimatedTask,
    GroundedEstimate,
    JudgeVerdicts,
    LineVerdict,
    SourceReference,
)
from app.generation.rag.retrieval.schemas import RetrievedChunk

USAGE = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "cost_usd": 0.0}


# --- _usage_of -------------------------------------------------------------


def test_usage_of_reads_both_counts() -> None:
    response = SimpleNamespace(usage=SimpleNamespace(input_tokens=7, output_tokens=3))

    assert _usage_of(response) == (7, 3)


def test_usage_of_is_zero_when_the_response_has_no_usage() -> None:
    assert _usage_of(SimpleNamespace(usage=None)) == (0, 0)


def test_usage_of_treats_none_counts_as_zero() -> None:
    response = SimpleNamespace(usage=SimpleNamespace(input_tokens=None, output_tokens=None))

    assert _usage_of(response) == (0, 0)


# --- _function_calls / _reasoning_summary ----------------------------------


def test_function_calls_selects_only_function_call_items() -> None:
    items = [
        SimpleNamespace(type="reasoning"),
        SimpleNamespace(type="function_call", name="a"),
        SimpleNamespace(type="message"),
    ]

    assert [c.name for c in _function_calls(items)] == ["a"]


def test_reasoning_summary_joins_texts_and_ignores_empty() -> None:
    items = [
        SimpleNamespace(type="reasoning", summary=[SimpleNamespace(text="one")]),
        SimpleNamespace(type="reasoning", summary=[SimpleNamespace(text="two")]),
        SimpleNamespace(type="message"),
    ]

    assert _reasoning_summary(items) == "one two"


def test_reasoning_summary_is_none_when_nothing_was_emitted() -> None:
    assert _reasoning_summary([SimpleNamespace(type="message")]) is None


# --- run_estimation_agent bookkeeping --------------------------------------


class _Responses:
    def __init__(self, scripted, parsed):
        self._scripted = scripted
        self._parsed = parsed
        self._i = 0
        self.creates: list[dict] = []
        self.parses: list[dict] = []

    async def create(self, **kwargs):
        self.creates.append(kwargs)
        output = self._scripted[min(self._i, len(self._scripted) - 1)]
        self._i += 1
        return SimpleNamespace(
            output=output,
            id=f"r{self._i}",
            usage=SimpleNamespace(input_tokens=100, output_tokens=10),
        )

    async def parse(self, **kwargs):
        self.parses.append(kwargs)
        return SimpleNamespace(output_parsed=self._parsed)


def _call(name, call_id, args):
    return SimpleNamespace(
        type="function_call", name=name, call_id=call_id, arguments=json.dumps(args)
    )


async def _empty_backend(args: SearchBudgetsArgs) -> list[dict]:
    return [{"id": 1, "estimated_hours": 100.0}]


def _run(scripted, *, parsed=None, max_iterations=10):
    fake = _Responses(scripted, parsed)
    result = asyncio.run(
        run_estimation_agent(
            "t",
            client=SimpleNamespace(responses=fake),
            model="gpt-5-mini",
            system_prompt="SYS",
            final_instruction="FIN",
            reasoning_effort="low",
            max_iterations=max_iterations,
            retrieval_backend=_empty_backend,
        )
    )
    return fake, result


def test_two_turns_then_a_parse_is_three_iterations() -> None:
    script = [
        [_call("search_budgets", "c1", {"query": "a", "filters": None})],
        [_call("calculate_estimate", "c2", {"components": []})],
        [SimpleNamespace(type="message")],
    ]
    fake, result = _run(script, parsed=AgentEstimate(
        components=[], total_hours=0, assumptions=[], confidence="low"))

    # 3 creates + 1 parse
    assert len(fake.creates) == 3
    assert result.iterations == 4


def test_usage_accumulates_across_turns() -> None:
    script = [
        [_call("search_budgets", "c1", {"query": "a", "filters": None})],
        [SimpleNamespace(type="message")],
    ]
    _fake, result = _run(script, parsed=AgentEstimate(
        components=[], total_hours=0, assumptions=[], confidence="low"))

    # two creates * 100/10, no usage on the parse
    assert result.usage is not None
    assert result.usage.tokens_in == 200
    assert result.usage.tokens_out == 20


def test_every_create_passes_store_model_and_the_same_tools() -> None:
    script = [
        [_call("search_budgets", "c1", {"query": "a", "filters": None})],
        [SimpleNamespace(type="message")],
    ]
    fake, _result = _run(script, parsed=AgentEstimate(
        components=[], total_hours=0, assumptions=[], confidence="low"))

    for call in fake.creates:
        assert call["store"] is True
        assert call["model"] == "gpt-5-mini"
        assert len(call["tools"]) == 3
        assert call["reasoning"]["effort"] == "low"


def test_a_parse_returning_none_is_no_final_estimate() -> None:
    script = [
        [_call("search_budgets", "c1", {"query": "auth", "filters": None})],
        [SimpleNamespace(type="message")],
    ]
    _fake, result = _run(script, parsed=None)

    assert result.stopped_reason == "no_final_estimate"
    assert result.estimate is None


# --- gate_line echoes the location ----------------------------------------


def _line(name: str = "Auth", hours: float = 400.0) -> EstimatedTask:
    return EstimatedTask(
        name=name,
        estimated_hours=hours,
        grounded=True,
        sources=[SourceReference(chunk_id=1, document_id=1, evidence="e")],
    )


def _chunk(hours: float | None = 400.0) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=1, document_id=1, chunk_type="budget_component",
        content="e", estimated_hours=hours,
    )


def test_gate_line_echoes_the_component_name() -> None:
    gate = gate_line(_line("Payments"), {1: _chunk()}, tolerance=0.5)

    assert gate.component == "Payments"


def test_gate_line_echoes_the_module_argument() -> None:
    gate = gate_line(_line(), {1: _chunk()}, tolerance=0.5, module="Backend")

    assert gate.module == "Backend"


def test_gate_line_defaults_the_module_to_empty() -> None:
    gate = gate_line(_line(), {1: _chunk()}, tolerance=0.5)

    assert gate.module == ""


# --- the judge request shape ----------------------------------------------


class _RecordingJudge:
    def __init__(self, verdicts: list[LineVerdict] | None = None, *, fail: bool = False):
        self.calls: list[dict] = []
        self._verdicts = verdicts or []
        self._fail = fail

    def complete_structured(self, **kwargs):
        self.calls.append(kwargs)
        if self._fail:
            raise RuntimeError("judge down")
        return JudgeVerdicts(verdicts=self._verdicts), dict(USAGE)


def _estimate(n: int) -> GroundedEstimate:
    tasks = [_line(f"t{i}") for i in range(n)]
    return GroundedEstimate(
        summary="s",
        modules=[EstimatedModule(name="M", tasks=tasks, estimated_hours=400 * n)],
        total_hours=400 * n,
        confidence_pct=80,
        grounded=True,
    )


def test_the_judge_asks_for_judge_verdicts_with_the_configured_model() -> None:
    from app.generation.rag.quality.hallucination import gate_estimate

    judge = _RecordingJudge([LineVerdict(line_index=0, entailed=True, reason="ok")])

    asyncio.run(
        gate_estimate(_estimate(1), [_chunk()], judge_model="my-judge", wrapper=judge)
    )

    assert judge.calls[0]["response_model"] is JudgeVerdicts
    assert judge.calls[0]["model"] == "my-judge"


def test_a_missing_verdict_degrades_the_line() -> None:
    """A judge that answers for fewer lines than it was given is not a pass."""
    from app.generation.rag.quality.hallucination import gate_estimate

    judge = _RecordingJudge([])  # no verdicts at all

    report = asyncio.run(gate_estimate(_estimate(1), [_chunk()], wrapper=judge))

    assert report.degraded_lines == 1


def test_a_judge_failure_does_not_degrade_the_line() -> None:
    from app.generation.rag.quality.hallucination import gate_estimate

    judge = _RecordingJudge(fail=True)

    report = asyncio.run(gate_estimate(_estimate(1), [_chunk()], wrapper=judge))

    assert report.grounded_lines == 1
    assert report.degraded_lines == 0


# --- validate_estimate inclusive bounds ------------------------------------


@pytest.mark.parametrize(
    ("hours", "expect_issue"),
    [
        (50.0, False),    # == min * 0.5, inclusive
        (49.9, True),     # just outside
        (200.0, False),   # == max * 2.0, inclusive
        (200.1, True),    # just outside
    ],
)
def test_validate_uses_inclusive_reference_bounds(hours, expect_issue) -> None:
    result = tools.validate_estimate(
        {"components": [{"name": "A", "estimated_hours": hours, "reference_amounts": [100.0]}],
         "total_hours": hours}
    )

    flagged = any("outside the plausible range" in issue for issue in result["issues"])
    assert flagged is expect_issue


def test_validate_counts_the_references_in_calculate_output() -> None:
    result = tools.calculate_estimate(
        {"components": [{"name": "A", "reference_amounts": [100.0, 200.0, 300.0]}]}
    )

    assert result["components"][0]["reference_count"] == 3


def test_calculate_reports_its_contingency_factor() -> None:
    result = tools.calculate_estimate(
        {"components": [{"name": "A", "reference_amounts": [100.0]}]}
    )

    assert result["contingency_factor"] == tools.CONTINGENCY_FACTOR


# --- runtime config coercion ----------------------------------------------


@pytest.mark.parametrize("raw", ["1", "true", "True", True])
def test_a_stored_true_boolean_is_read_as_true(raw) -> None:
    from app.runtime_config import effective_config

    class _Redis:
        def hgetall(self, key):
            return {"hallucination_gate_enabled": raw}

    assert effective_config(_Redis())["hallucination_gate_enabled"] is True


@pytest.mark.parametrize("raw", ["0", "false", "False", False])
def test_a_stored_false_boolean_is_read_as_false(raw) -> None:
    from app.runtime_config import effective_config

    class _Redis:
        def hgetall(self, key):
            return {"augmentation_enabled": raw}

    assert effective_config(_Redis())["augmentation_enabled"] is False


def test_an_unparseable_number_falls_back_to_the_default() -> None:
    from app.runtime_config import effective_config

    class _Redis:
        def hgetall(self, key):
            return {"hallucination_numeric_tolerance": "not-a-number"}

    assert isinstance(effective_config(_Redis())["hallucination_numeric_tolerance"], float)

# --- the request payload and the parallel attribution ----------------------


def test_the_first_call_sends_the_transcript_as_the_user_turn() -> None:
    """The transcript is the whole input; a call that omits it is unusable."""
    fake, _result = _run(
        [[SimpleNamespace(type="message")]],
        parsed=AgentEstimate(components=[], total_hours=0, assumptions=[], confidence="low"),
    )

    first_input = fake.creates[0]["input"]
    assert first_input == [{"role": "user", "content": "t"}]


def test_the_first_parallel_step_carries_the_reasoning_summary() -> None:
    from types import SimpleNamespace as NS

    burst = [
        NS(type="function_call", name="search_budgets", call_id="c1",
           arguments=json.dumps({"query": "a", "filters": None})),
        NS(type="function_call", name="search_budgets", call_id="c2",
           arguments=json.dumps({"query": "b", "filters": None})),
    ]
    script = [[NS(type="reasoning", summary=[NS(text="decompose")]), *burst],
              [NS(type="message")]]
    _fake, result = _run(
        script,
        parsed=AgentEstimate(components=[], total_hours=0, assumptions=[], confidence="low"),
    )

    assert result.trace.steps[0].reasoning_summary == "decompose"
    assert "parallel tool call" in result.trace.steps[1].reasoning_summary


def test_step_numbers_start_at_one_and_increment() -> None:
    script = [
        [_call("search_budgets", "c1", {"query": "a", "filters": None})],
        [_call("search_budgets", "c2", {"query": "b", "filters": None})],
        [SimpleNamespace(type="message")],
    ]
    _fake, result = _run(
        script,
        parsed=AgentEstimate(components=[], total_hours=0, assumptions=[], confidence="low"),
    )

    assert [step.step for step in result.trace.steps] == [1, 2]
