"""Agent-level sandboxing (spec 031, Track 0): privilege + arguments + tenancy + audit.

`privilege.py` already enforces minimum privilege over READ tools. This module extends
that to the one place it really bites — an agent that can WRITE — with three
deterministic layers, all in plain Python. There is no process isolation or OS sandbox
here; that is not what "sandboxing" means at this layer. It means:

1. GRANTS with a RISK dimension, verified at graph-build time so a misconfiguration
   fails the startup instead of a runtime call.
2. ARGUMENT VALIDATION before execution, including the tenancy check that stops one run
   writing another run's estimate.
3. AUDIT of every intent WITH EFFECTS, including the denied and the deferred ones.

Hours, not engineer-days: the whole repo says hours and no conversion constant exists.
"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.domain.graph.supervisor import sandbox as sb


def _settings(monkeypatch, **kwargs):
    settings = Settings(_env_file=None, DEEPSEEK_API_KEY="k", **kwargs)
    monkeypatch.setattr(sb, "get_settings", lambda: settings)
    return settings


def _state(**overrides):
    base = {
        "estimation_id": "e1",
        "estimate": {"total_hours": 100, "components": []},
        "human_decision": None,
    }
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- #
# Layer 1 — the grant table and its risk classification                       #
# --------------------------------------------------------------------------- #
def test_every_granted_tool_has_a_declared_risk() -> None:
    """The grant table may not name a tool the risk table does not classify."""
    for agent, tools in sb.AGENT_TOOL_GRANTS.items():
        for tool in tools:
            assert tool in sb.TOOL_RISK, f"{agent} is granted unclassified {tool}"


def test_the_write_capability_lives_in_its_own_agent() -> None:
    """The four read agents cannot save even by accident: the grant is not in their row."""
    assert sb.AGENT_TOOL_GRANTS["persistence_agent"] == frozenset({sb.SAVE_ESTIMATE_TOOL})
    for agent in ("requirements_extractor", "budget_searcher", "estimate_generator",
                  "coherence_validator", "supervisor"):
        assert sb.SAVE_ESTIMATE_TOOL not in sb.AGENT_TOOL_GRANTS[agent]


def test_the_save_tool_is_classified_irreversible() -> None:
    assert sb.TOOL_RISK[sb.SAVE_ESTIMATE_TOOL] is sb.ToolRisk.IRREVERSIBLE


def test_verify_tool_grants_rejects_a_tool_with_no_declared_risk() -> None:
    """A typo or a renamed tool becomes a startup crash, not a latent hole."""
    with pytest.raises(sb.GrantVerificationError):
        sb.verify_tool_grants(known_tools={sb.SAVE_ESTIMATE_TOOL})


def test_verify_tool_grants_accepts_the_shipped_table() -> None:
    sb.verify_tool_grants()  # must not raise


# --------------------------------------------------------------------------- #
# Layer 2 — guard_action: privilege, arguments, tenancy, irreversibility      #
# --------------------------------------------------------------------------- #
def _req(**overrides):
    base = dict(
        agent="persistence_agent",
        tool=sb.SAVE_ESTIMATE_TOOL,
        args={"estimation_id": "e1", "estimate": {"total_hours": 100}},
        estimation_id="e1",
        step=1,
    )
    base.update(overrides)
    return sb.ActionRequest(**base)


def test_a_read_tool_is_allowed_without_human_approval() -> None:
    decision = sb.guard_action(
        _req(agent="budget_searcher", tool="search_budgets", args={"query": "x"}), _state()
    )
    assert decision.allowed is True
    assert decision.requires_human_approval is False


def test_an_agent_outside_the_grant_is_denied() -> None:
    decision = sb.guard_action(
        _req(agent="requirements_extractor", tool=sb.SAVE_ESTIMATE_TOOL), _state()
    )
    assert decision.allowed is False
    assert "not granted" in decision.reason


def test_an_irreversible_write_without_approval_is_deferred_not_executed() -> None:
    """No human approve yet: the write is allowed to be attempted but must wait."""
    decision = sb.guard_action(_req(), _state(human_decision=None))
    assert decision.allowed is True
    assert decision.requires_human_approval is True


def test_an_irreversible_write_with_human_approval_proceeds() -> None:
    decision = sb.guard_action(_req(), _state(human_decision={"decision": "approve"}))
    assert decision.allowed is True
    assert decision.requires_human_approval is False


def test_a_rejected_estimate_never_authorises_the_write() -> None:
    decision = sb.guard_action(_req(), _state(human_decision={"decision": "reject"}))
    assert decision.requires_human_approval is True


def test_tenancy_mismatch_on_the_request_is_denied() -> None:
    decision = sb.guard_action(_req(estimation_id="other"), _state())
    assert decision.allowed is False
    assert "does not match" in decision.reason


def test_tenancy_mismatch_inside_the_arguments_is_denied() -> None:
    decision = sb.guard_action(
        _req(args={"estimation_id": "other", "estimate": {"total_hours": 1}}), _state()
    )
    assert decision.allowed is False


def test_a_write_without_an_estimate_payload_is_denied() -> None:
    decision = sb.guard_action(_req(args={"estimation_id": "e1"}), _state())
    assert decision.allowed is False
    assert "estimate" in decision.reason


def test_arguments_must_be_an_object() -> None:
    decision = sb.guard_action(_req(args="not-a-dict"), _state())
    assert decision.allowed is False


def test_redaction_masks_free_text_and_truncates_long_strings() -> None:
    redacted = sb._redact({"transcript": "secret words", "note": "x", "short": "ok"})
    assert redacted["transcript"] == sb.REDACTED
    assert redacted["note"] == sb.REDACTED
    assert redacted["short"] == "ok"

    long = "a" * 200
    assert len(sb._redact({"body": long})["body"]) < len(long)


# --------------------------------------------------------------------------- #
# Layer 3 — execute_guarded: every intent with effects is audited             #
# --------------------------------------------------------------------------- #
def _run(coro):
    import asyncio

    return asyncio.run(coro)


def test_a_denied_action_never_reaches_the_sink(monkeypatch) -> None:
    _settings(monkeypatch)
    calls: list[tuple] = []

    def sink(estimation_id, estimate):
        calls.append((estimation_id, estimate))
        return {"ok": True}

    envelope, contribution = _run(
        sb.execute_guarded(
            _req(agent="requirements_extractor", tool=sb.SAVE_ESTIMATE_TOOL), _state(), sink=sink
        )
    )
    assert envelope["ok"] is False
    assert contribution["outcome"] == "denied"
    assert calls == []


def test_an_unapproved_write_is_deferred_and_not_persisted(monkeypatch) -> None:
    _settings(monkeypatch)
    calls: list[tuple] = []

    def sink(estimation_id, estimate):
        calls.append((estimation_id, estimate))
        return {"ok": True}

    envelope, contribution = _run(sb.execute_guarded(_req(), _state(), sink=sink))
    assert envelope["ok"] is False
    assert envelope["error"] == "awaiting_human_approval"
    assert contribution["outcome"] == "deferred"
    assert calls == []


def test_an_approved_write_reaches_the_sink_once(monkeypatch) -> None:
    _settings(monkeypatch)
    calls: list[tuple] = []

    def sink(estimation_id, estimate):
        calls.append((estimation_id, estimate))
        return {"ok": True, "stored": True}

    envelope, contribution = _run(
        sb.execute_guarded(_req(), _state(human_decision={"decision": "approve"}), sink=sink)
    )
    assert envelope["ok"] is True
    assert contribution["outcome"] == "ok"
    assert len(calls) == 1
    assert calls[0][0] == "e1"


def test_a_failing_sink_becomes_an_error_row_not_a_crash(monkeypatch) -> None:
    _settings(monkeypatch)

    def sink(estimation_id, estimate):
        raise RuntimeError("disk full")

    envelope, contribution = _run(
        sb.execute_guarded(_req(), _state(human_decision={"decision": "approve"}), sink=sink)
    )
    assert envelope["ok"] is False
    assert contribution["outcome"] == "error"
    assert "disk full" in contribution["summary"]


def test_the_contribution_carries_the_same_digest_shape_as_a_read(monkeypatch) -> None:
    """A write's fingerprint must be comparable with a read's, so the trail reads as one."""
    _settings(monkeypatch)
    _envelope, contribution = _run(
        sb.execute_guarded(
            _req(), _state(human_decision={"decision": "approve"}), sink=lambda i, e: {"ok": True}
        )
    )
    assert contribution["args_digest"] == sb._digest(_req().args)
    assert contribution["agent"] == "persistence_agent"
    assert contribution["tool"] == sb.SAVE_ESTIMATE_TOOL
