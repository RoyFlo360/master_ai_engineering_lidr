"""The agent's reason→act→observe trace, as a shared contract (Session 12 live).

Where it lives and why: ``app.generation.agentic`` *produces* the trace and the
RAG response schemas (``GenerateResult`` / ``TaskHoursResult``) *carry* it so a
client can render the ``STEP N`` trace beside the structure and the hours. If the
trace lived in ``agentic``, ``rag`` would have to import a sibling to embed it —
forbidden by ``rules/development.md``. ``app/domain/schemas`` is the one layer both
siblings may import, so the trace lives here.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field

# Strip NUL and other control characters a model may emit inside a malformed
# unicode escape, so a glitch never poisons the readable trace or the deliverable.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_EMPTY_TRACE = "(no tool steps — the agent answered without calling any tool)"


class AgentStep(BaseModel):
    """One reason→act→observe step of the loop."""

    step: int = Field(ge=1)
    reasoning_summary: str | None = None
    tool: str = Field(description="Name of the invoked tool.")
    tool_args: dict[str, Any] = Field(description="Arguments the model passed.")
    observation: str = Field(description="Human-readable summary of the result.")


class AgentTrace(BaseModel):
    """The ordered record of everything the agent did."""

    steps: list[AgentStep] = Field(default_factory=list)

    def render(self) -> str:
        """Render the ``STEP N`` console format from the statement."""
        if not self.steps:
            return _EMPTY_TRACE
        blocks: list[str] = []
        for step in self.steps:
            reasoning = step.reasoning_summary or "(no reasoning summary emitted)"
            args = _CONTROL_CHARS.sub(
                "", json.dumps(step.tool_args, ensure_ascii=False, default=str)
            )
            blocks.append(
                f"STEP {step.step}\n"
                f"  reasoning:   {reasoning}\n"
                f"  action:      {step.tool}({args})\n"
                f"  observation: {step.observation}"
            )
        return "\n\n".join(blocks)
