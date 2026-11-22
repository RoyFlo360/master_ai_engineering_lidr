"""Gray-box tests for the manual agent loop (Session 12).

A scripted fake Responses client drives the whole loop with no network and no
`openai` import. This is the only category that proves the *wire* facts the brief
cares about: the `call_id` echo, the `function_call_output` shape, the chaining
kwargs, and the three stop reasons.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import app.generation.agentic.agent_tools as tools_module
from app.generation.agentic.agent_loop import run_estimation_agent
from app.generation.agentic.agent_schemas import (
    AgentComponent,
    AgentEstimate,
    SearchBudgetsArgs,
)

SYSTEM = "SYSTEM PROMPT"
FINAL = "FINAL INSTRUCTION"


def _call(name: str, call_id: str, arguments: dict):
    return SimpleNamespace(
        type="function_call", name=name, call_id=call_id, arguments=json.dumps(arguments)
    )


def _reasoning(text: str):
    return SimpleNamespace(type="reasoning", summary=[SimpleNamespace(text=text)])


def _message():
    return SimpleNamespace(type="message", role="assistant", content=[])


class _FakeResponses:
    def __init__(self, scripted: list[list], parsed: AgentEstimate | None) -> None:
        self._scripted = scripted
        self._parsed = parsed
        self._i = 0
        self.create_calls: list[dict] = []
        self.parse_calls: list[dict] = []

    async def create(self, **kwargs):
        self.create_calls.append(kwargs)
        output = self._scripted[min(self._i, len(self._scripted) - 1)]
        self._i += 1
        return SimpleNamespace(output=output, id=f"resp_{self._i}")

    async def parse(self, **kwargs):
        self.parse_calls.append(kwargs)
        return SimpleNamespace(output_parsed=self._parsed)


class _FakeClient:
    def __init__(self, responses: _FakeResponses) -> None:
        self.responses = responses


async def _stub_backend(args: SearchBudgetsArgs) -> list[dict]:
    return [{"id": 1, "estimated_hours": 100.0}]


def _final() -> AgentEstimate:
    return AgentEstimate(
        components=[AgentComponent(name="Auth", estimated_hours=115.0, rationale="median+buffer")],
        total_hours=115.0,
        assumptions=["Rails/Postgres as stated."],
        confidence="medium",
    )


def _happy_script() -> list[list]:
    return [
        [
            _reasoning("Decompose and search each component."),
            _call("search_budgets", "call_1", {"query": "auth backend", "filters": None}),
            _call("search_budgets", "call_2", {"query": "mobile app", "filters": None}),
        ],
        [_call("calculate_estimate", "call_3",
               {"components": [{"name": "Auth", "reference_amounts": [100.0]}]})],
        [_call("validate_estimate", "call_4",
               {"components": [{"name": "Auth", "estimated_hours": 115.0,
                                "reference_amounts": [100.0]}], "total_hours": 115.0})],
        [_message()],
    ]


def _run(scripted, *, parsed=None, max_iterations=10, backend=_stub_backend):
    fake = _FakeResponses(scripted, parsed if parsed is not None else _final())
    result = __import__("asyncio").run(
        run_estimation_agent(
            "transcript text",
            client=_FakeClient(fake),
            model="gpt-5-mini",
            system_prompt=SYSTEM,
            final_instruction=FINAL,
            max_iterations=max_iterations,
            retrieval_backend=backend,
        )
    )
    return fake, result


# --- happy path ------------------------------------------------------------


def test_happy_path_makes_two_searches_calculates_and_validates() -> None:
    fake, result = _run(_happy_script())
    tools = [step.tool for step in result.trace.steps]

    assert tools.count("search_budgets") == 2
    assert "calculate_estimate" in tools
    assert "validate_estimate" in tools
    assert result.stopped_reason == "completed"
    assert result.estimate is not None
    assert fake.parse_calls


def test_every_step_carries_reasoning_action_and_observation() -> None:
    _fake, result = _run(_happy_script())

    for step in result.trace.steps:
        assert step.tool
        assert step.observation
    assert result.trace.steps[0].reasoning_summary == "Decompose and search each component."


# --- the wire facts --------------------------------------------------------


def test_call_ids_are_echoed_back_as_json_strings() -> None:
    fake, _result = _run(_happy_script())
    second_input = fake.create_calls[1]["input"]

    echoed = {item["call_id"] for item in second_input}
    assert echoed == {"call_1", "call_2"}
    for item in second_input:
        assert item["type"] == "function_call_output"
        assert isinstance(item["output"], str)


def test_the_first_call_sends_the_tools_and_reasoning_config() -> None:
    fake, _result = _run(_happy_script())
    first = fake.create_calls[0]

    assert len(first["tools"]) == 3
    assert first["store"] is True
    assert first["reasoning"]["effort"] == "medium"
    assert first["reasoning"]["summary"] == "auto"
    assert first["instructions"] == SYSTEM


def test_later_calls_chain_on_the_previous_response() -> None:
    fake, _result = _run(_happy_script())

    assert fake.create_calls[1]["previous_response_id"] == "resp_1"


# --- stop reasons ----------------------------------------------------------


def test_max_iterations_safeguard_stops_without_a_final_parse() -> None:
    never = [[_call("search_budgets", "c", {"query": "loop", "filters": None})]]
    fake, result = _run(never, max_iterations=3)

    assert result.stopped_reason == "max_iterations"
    assert result.estimate is None
    assert fake.parse_calls == []


# --- scope: no evidence, no estimate ---------------------------------------


async def _no_hits(args: SearchBudgetsArgs) -> list[dict]:
    return []


def test_an_out_of_domain_transcript_is_refused_before_the_final_parse() -> None:
    """The reported bug: a wooden house produced 5,929 h and zero tool steps."""
    fake, result = _run([[_message()]])

    assert result.stopped_reason == "out_of_scope"
    assert result.estimate is None
    # Refusing must cost nothing extra: no parse call is spent on an invention.
    assert fake.parse_calls == []
    assert result.message is not None
    assert "not treated as a software project" in result.message
    assert "submit it again" in result.message


def test_the_refusal_still_reports_what_the_run_spent() -> None:
    _fake, result = _run([[_message()]])

    # Tokens are real even when no estimate is returned; the cost is priced by the
    # route (this fake reports no usage, so the counts are zero, not absent).
    assert result.usage is not None
    assert result.usage.cost_usd == 0.0


def test_software_without_a_comparable_budget_gets_its_own_reason() -> None:
    """A corpus gap is not the same fact as an out-of-domain transcript."""
    script = [
        [_call("search_budgets", "c1", {"query": "auth backend", "filters": None})],
        [_message()],
    ]
    fake, result = _run(script, backend=_no_hits)

    assert result.stopped_reason == "out_of_scope"
    assert result.estimate is None
    assert fake.parse_calls == []
    assert result.message is not None
    assert "no analogous budgets" in result.message


def test_retrieved_evidence_is_what_earns_an_estimate() -> None:
    """The counterpart to the two refusals: one hit is enough to proceed."""
    fake, result = _run(_happy_script())

    assert result.stopped_reason == "completed"
    assert result.estimate is not None
    assert result.message is None
    assert fake.parse_calls


def test_a_failed_final_parse_is_a_stop_reason_not_a_crash() -> None:
    class _Raising(_FakeResponses):
        async def parse(self, **kwargs):
            raise RuntimeError("schema mismatch")

    # One grounded search, so the run reaches the final parse instead of being
    # refused by the out-of-scope gate.
    script = [
        [_call("search_budgets", "c1", {"query": "auth", "filters": None})],
        [_message()],
    ]
    fake = _Raising(script, _final())
    result = __import__("asyncio").run(
        run_estimation_agent(
            "t", client=_FakeClient(fake), model="m",
            system_prompt=SYSTEM, final_instruction=FINAL, retrieval_backend=_stub_backend,
        )
    )

    assert result.stopped_reason == "no_final_estimate"
    assert result.estimate is None


# --- resilience ------------------------------------------------------------


def test_bad_tool_arguments_do_not_kill_the_loop() -> None:
    script = [
        [_call("calculate_estimate", "c1", {"components": [{"name": "A"}]})],
        [_message()],
    ]
    _fake, result = _run(script)

    assert result.trace.steps[0].tool == "calculate_estimate"
    assert "error" in result.trace.steps[0].observation.lower()


def test_an_injected_backend_is_used_and_the_default_is_never_called(monkeypatch) -> None:
    def _boom(*args, **kwargs):
        raise AssertionError("the default retrieval backend must not run")

    monkeypatch.setattr(tools_module, "default_retrieval_backend", _boom)

    _fake, result = _run(_happy_script())

    assert result.trace.steps[0].tool == "search_budgets"
