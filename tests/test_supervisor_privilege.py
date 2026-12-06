"""Least privilege over tools + the audit trail (spec 030, Level 3).

"Each agent only accesses its own tools" is a sentence until something enforces it.
This module is the enforcement: a declarative table of what each agent may call, and a
guarded dispatcher that checks the table BEFORE executing and records every attempt —
allowed or denied — as a structlog event.

The privilege tests spy on the MODULE-LEVEL `dispatch_tool` import. That is the whole
guarantee: a denial must never reach the real dispatcher, and a lazy import inside the
function would make the spy impossible and the guarantee unprovable.
"""

from __future__ import annotations

import asyncio

import pytest

from app.config import Settings
from app.domain.graph.supervisor import privilege as priv


def _settings(monkeypatch, **kwargs):
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", **kwargs)
    monkeypatch.setattr(priv, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def calls(monkeypatch):
    """Replace the module-level dispatch_tool with a recorder."""
    seen: list[tuple] = []

    async def _fake_dispatch_tool(name, raw_args, *, backend=None):
        seen.append((name, dict(raw_args)))
        if name == "search_budgets":
            return {"items": [{"estimated_hours": 40.0, "budget_id": "B-1"}], "summary": "1 item"}
        if name == "calculate_estimate":
            return {"total_hours": 40.0, "components": [], "summary": "total=40h"}
        if name == "validate_estimate":
            return {"ok": True, "issues": [], "summary": "passed"}
        raise ValueError(f"unexpected tool {name}")

    monkeypatch.setattr(priv, "dispatch_tool", _fake_dispatch_tool)
    return seen


# --------------------------------------------------------------------------- #
# The table is the contract                                                   #
# --------------------------------------------------------------------------- #
def test_the_privilege_table_is_exactly_the_exercises_table() -> None:
    assert priv.AGENT_PRIVILEGES == {
        "supervisor": frozenset(),
        "requirements_extractor": frozenset(),
        "budget_searcher": frozenset({"search_budgets"}),
        "estimate_generator": frozenset({priv.CALCULATE_TOOL}),
        "coherence_validator": frozenset({"validate_estimate"}),
    }


def test_every_agent_sees_at_most_one_tool() -> None:
    for agent, tools in priv.AGENT_PRIVILEGES.items():
        assert len(tools) <= 1, agent


def test_the_calculate_tool_is_the_briefs_name() -> None:
    assert priv.CALCULATE_TOOL == "calculate_estimate"


def test_an_unknown_agent_has_no_privilege() -> None:
    assert priv.allowed_tools("nobody") == frozenset()


def test_assert_allowed_raises_with_a_useful_message() -> None:
    with pytest.raises(priv.PrivilegeViolation) as exc:
        priv.assert_allowed("requirements_extractor", "search_budgets")
    assert "requirements_extractor" in str(exc.value)
    assert "search_budgets" in str(exc.value)
    assert "NO tools" in str(exc.value)


def test_the_requirements_extractor_may_call_nothing() -> None:
    assert priv.allowed_tools("requirements_extractor") == frozenset()


# --------------------------------------------------------------------------- #
# The guarded dispatcher                                                      #
# --------------------------------------------------------------------------- #
def test_a_denied_call_never_reaches_dispatch(monkeypatch, calls) -> None:
    _settings(monkeypatch)
    result, contribution = asyncio.run(
        priv.guarded_dispatch("requirements_extractor", "search_budgets", {"query": "x"}, step=1)
    )
    assert calls == [], "a denied tool call must never reach the dispatcher"
    assert result["ok"] is False
    assert result["error"] == "privilege_denied"
    assert contribution["outcome"] == "denied"


def test_a_denial_is_logged_at_error_level(monkeypatch, calls, capsys) -> None:
    """structlog writes to stderr by default in this repo's config."""
    import structlog

    structlog.configure(
        processors=[structlog.processors.KeyValueRenderer(key_order=["event"])],
        logger_factory=structlog.PrintLoggerFactory(),
    )
    _settings(monkeypatch)
    asyncio.run(
        priv.guarded_dispatch("requirements_extractor", "search_budgets", {}, step=1)
    )
    captured = capsys.readouterr()
    assert "agent_privilege_denied" in captured.err + captured.out


def test_strict_mode_raises_instead_of_returning_an_envelope(monkeypatch, calls) -> None:
    _settings(monkeypatch, SUPERVISOR_PRIVILEGE_STRICT=True)
    with pytest.raises(priv.PrivilegeViolation):
        asyncio.run(
            priv.guarded_dispatch("requirements_extractor", "search_budgets", {}, step=1)
        )
    assert calls == []


def test_an_allowed_call_executes_and_audits(monkeypatch, calls) -> None:
    _settings(monkeypatch)
    result, contribution = asyncio.run(
        priv.guarded_dispatch(
            "budget_searcher", "search_budgets", {"query": "billing"}, step=2, backend=object()
        )
    )
    assert calls == [("search_budgets", {"query": "billing"})]
    assert result["items"]
    assert contribution == {
        "step": 2,
        "agent": "budget_searcher",
        "action": "tool:search_budgets",
        "tool": "search_budgets",
        "outcome": "ok",
        "summary": "1 item",
        "args_digest": priv._digest({"query": "billing"}),
        "duration_ms": contribution["duration_ms"],
    }
    assert isinstance(contribution["duration_ms"], int)


def test_the_same_arguments_produce_the_same_digest() -> None:
    assert priv._digest({"a": 1, "b": 2}) == priv._digest({"b": 2, "a": 1})
    assert len(priv._digest({"a": 1})) == 12
    assert priv._digest({"a": 1}) != priv._digest({"a": 2})


def test_a_throwing_tool_becomes_an_error_row_not_a_crash(monkeypatch) -> None:
    _settings(monkeypatch)

    async def _boom(name, raw_args, *, backend=None):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(priv, "dispatch_tool", _boom)
    result, contribution = asyncio.run(
        priv.guarded_dispatch("budget_searcher", "search_budgets", {"query": "x"}, step=3)
    )
    assert result["ok"] is False
    assert result["error"] == "RuntimeError"
    assert contribution["outcome"] == "error"


def test_model_only_actions_appear_in_the_trail(monkeypatch) -> None:
    """Without this the tool-free extractor would be invisible in the audit trail."""
    _settings(monkeypatch)
    row = priv.record_model_action(
        "requirements_extractor", "extract_requirements", step=0, summary="4 requirements"
    )
    assert row["agent"] == "requirements_extractor"
    assert row["tool"] is None
    assert row["outcome"] == "ok"
    assert row["summary"] == "4 requirements"


def test_the_argument_preview_is_truncated(monkeypatch) -> None:
    _settings(monkeypatch, SUPERVISOR_AUDIT_ARGS_PREVIEW_CHARS=20)
    preview = priv._preview({"transcript": "x" * 500})
    assert len(preview) <= 20
