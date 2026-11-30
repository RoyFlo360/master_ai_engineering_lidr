"""Build the user message for the structure phase (Session 13).

The prompt *templates* live on disk under ``app/prompts/rag_structure/v1/`` and are
rendered by ``app/prompts/loader.py`` (the prompt law: no prompt text assembled in
Python). This module is the named seam the conductor calls, so a caller does not
reach into Jinja directly.
"""

from __future__ import annotations

from app.prompts.loader import render_structure_prompt


def build_structure_user_message(query) -> str:
    """Return the rendered user message for one ``EstimationQuery``."""
    _system, user = render_structure_prompt(query)
    return user


def build_structure_system_prompt() -> str:
    """Return the rendered system prompt for the structure phase."""
    system, _user = render_structure_prompt(_EMPTY_QUERY_PROXY)
    return system


class _EmptyQuery:
    summary = ""
    search_query = ""
    sector = None
    technologies: list[str] = []


_EMPTY_QUERY_PROXY = _EmptyQuery()
