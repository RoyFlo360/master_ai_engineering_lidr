"""Jinja2 loader for versioned prompt templates.

The on-disk layout is ``app/prompts/<use_case>/<version>/<role>.j2``. Versioning
is required from day one: switching prompts becomes a string change at the
call site (``version="v2"``), not a code refactor.
"""

from __future__ import annotations
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.schemas.new_estimation_schema import (
    DetailLevel,
    EstimationRequest,
    EstimationResult,
    OutputFormat,
    ProjectType,
)
from app.sessions.models import ProjectMetadata

_BASE_DIR = Path(__file__).resolve().parent

_env = Environment(
    loader=FileSystemLoader(_BASE_DIR),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    autoescape=False,
    keep_trailing_newline=True,
)


def render_estimation_prompt(
    request: EstimationRequest,
    version: str = "v1",
) -> tuple[str, str]:
    """Render the system and user prompts for the estimation use case.

    Returns:
        A tuple ``(system_prompt, user_prompt)`` ready to be sent to the LLM
        as separate ``role: "system"`` and ``role: "user"`` messages.
    """
    context = {
        "description": request.description,
        "project_type": request.project_type.value,
        "detail_level": request.detail_level.value,
        "output_format": request.output_format.value,
    }
    system = _env.get_template(f"estimation/{version}/system.j2").render(**context)
    user = _env.get_template(f"estimation/{version}/user.j2").render(**context)
    return system, user


def render_conversational_prompt(
    *,
    description: str,
    project_type: ProjectType,
    detail_level: DetailLevel,
    output_format: OutputFormat,
    metadata: ProjectMetadata,
    version: str = "v2",
    tier: object | None = None,
    critic_feedback: object | None = None,
) -> tuple[str, str]:
    """Render the conversational system/user prompts (Session 5+).

    v2 (Session 5 exercise) carries only ``<project_metadata>``.
    v3 (Session 6 live) adds the ``<audience>`` block driven by ``tier`` and the
    optional ``<critic_feedback>`` block consumed by the Boss orchestrator. Both
    blocks degrade gracefully if their inputs are missing, so v2 ignores them.
    """
    context = {
        "description": description,
        "project_type": project_type.value,
        "detail_level": detail_level.value,
        "output_format": output_format.value,
        "metadata": metadata,
        "metadata_is_empty": metadata.is_empty(),
        "tier": tier.value if hasattr(tier, "value") else (tier or "default"),
        "critic_feedback": critic_feedback,
    }
    system = _env.get_template(f"estimation/{version}/system.j2").render(**context)
    user = _env.get_template(f"estimation/{version}/user.j2").render(**context)
    return system, user


def render_conversation_summary_prompt(
    *,
    previous_summary: str | None,
    evicted: list,
    version: str = "v1",
) -> tuple[str, str]:
    """Render the prompts used by the ``CumulativeSummarizer``.

    ``evicted`` is a list of ``Message``-like objects (``role``, ``content``).
    """
    context = {
        "previous_summary": previous_summary or "",
        "evicted": evicted,
    }
    system = _env.get_template(f"conversation_summary/{version}/system.j2").render(**context)
    user = _env.get_template(f"conversation_summary/{version}/user.j2").render(**context)
    return system, user


def render_critic_prompt(
    *,
    transcript: str,
    metadata: ProjectMetadata,
    tier: object,
    result: EstimationResult,
    version: str = "v1",
) -> tuple[str, str]:
    """Render the Critic prompts (Session 6).

    ``tier`` can be a ``Tier`` enum or its string value; both are accepted.
    """
    context = {
        "transcript": transcript,
        "metadata": metadata,
        "tier": tier.value if hasattr(tier, "value") else str(tier),
        "result": result,
    }
    system = _env.get_template(f"critic/{version}/system.j2").render(**context)
    user = _env.get_template(f"critic/{version}/user.j2").render(**context)
    return system, user


def render_metadata_extraction_prompt(
    *,
    transcript: str,
    result: EstimationResult,
    previous: ProjectMetadata,
    version: str = "v1",
) -> tuple[str, str]:
    """Render the prompts used by the metadata extractor (Session 5).

    The extractor is a second LLM call per turn: it reads the latest user
    transcript and assistant estimation, plus the metadata accumulated so far,
    and returns a partial ``ProjectMetadata`` Pydantic object (Instructor).
    """
    context = {
        "transcript": transcript,
        "result": result,
        "phases": result.phases,
        "previous": previous,
        "previous_is_empty": previous.is_empty(),
    }
    system = _env.get_template(f"metadata_extraction/{version}/system.j2").render(**context)
    user = _env.get_template(f"metadata_extraction/{version}/user.j2").render(**context)
    return system, user


def render_agent_prompt(version: str = "v1") -> tuple[str, str]:
    """Render the agent's system prompt and final instruction (Session 12).

    Returns ``(system_prompt, final_instruction)``. The templates carry no
    variables beyond the version directory, so this is a plain render: no prompt
    text is ever assembled in Python (rules/development.md's prompt law).
    """
    system = _env.get_template(f"agentic_estimation/{version}/system.j2").render()
    final = _env.get_template(
        f"agentic_estimation/{version}/final_instruction.j2"
    ).render()
    return system, final


def render_structure_prompt(query) -> tuple[str, str]:
    """Render the deterministic structure prompts from an ``EstimationQuery`` (S13).

    ``query`` is duck-typed (``summary``/``search_query``/``sector``/
    ``technologies``) so this module does not import the rag schemas and create a
    cycle.
    """
    context = {
        "summary": query.summary,
        "search_query": query.search_query,
        "sector": getattr(query, "sector", None),
        "technologies": getattr(query, "technologies", []),
    }
    system = _env.get_template("rag_structure/v1/system.j2").render(**context)
    user = _env.get_template("rag_structure/v1/user.j2").render(**context)
    return system, user


def render_agent_structure_prompt(version: str = "v1") -> tuple[str, str]:
    """Render the agent's structure system prompt and final instruction (S13)."""
    system = _env.get_template(f"agentic_structure/{version}/system.j2").render()
    final = _env.get_template(f"agentic_structure/{version}/final_instruction.j2").render()
    return system, final


def render_agent_hours_recovery_prompt(version: str = "v1") -> tuple[str, str]:
    """Render the agent's hours-recovery system prompt and final instruction (S13)."""
    system = _env.get_template(f"agentic_hours_recovery/{version}/system.j2").render()
    final = _env.get_template(
        f"agentic_hours_recovery/{version}/final_instruction.j2"
    ).render()
    return system, final

def render_graph_system_prompt(stage: str, version: str = "v1") -> str:
    """Render one graph node's system prompt (Session 13).

    ``stage`` is ``"extract"``, ``"classify"`` or ``"estimate"``; the template
    lives under ``graph/<version>/<stage>.j2``. The user message is data (the
    transcript, the requirements, the references) and is built by the node.
    """
    return _env.get_template(f"graph/{version}/{stage}.j2").render()


def render_graph_agent_system_prompt(stage: str, version: str = "v1") -> str:
    """Render a live agent node's system prompt (Session 13 live).

    ``stage`` is ``"classifier"`` or ``"analysis"``; the template lives under
    ``graph_agents/<version>/<stage>.j2``. Like the pre-work renderer, the user
    message is data and is built by the node — never concatenated here.
    """
    return _env.get_template(f"graph_agents/{version}/{stage}.j2").render()

