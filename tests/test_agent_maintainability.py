"""Maintainability invariants for the agentic package (Session 12).

Structural facts the type system cannot express. They are read from source text
and from ``sys.modules`` because that is the only honest way to pin "this module
must NOT import that one".
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.generation.agentic.agent_tools import TOOL_SCHEMAS

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENTIC = REPO_ROOT / "app" / "generation" / "agentic"


def test_agent_loop_never_imports_the_llm_wrapper() -> None:
    """The raw Responses loop is the deliberate exception; pin the absence.

    The docstring may *mention* the wrapper (it explains the exception); what must
    not happen is importing it.
    """
    import re

    source = (AGENTIC / "agent_loop.py").read_text(encoding="utf-8")
    import_lines = [
        line for line in source.splitlines()
        if re.match(r"\s*(from|import)\s", line)
    ]

    assert not any("LLMWrapper" in line or "llm_wrapper" in line for line in import_lines)


def test_the_agentic_package_imports_no_heavy_or_presentation_stack() -> None:
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in AGENTIC.glob("*.py")
    )

    for forbidden in ("import torch", "import streamlit", "import ragas", "sentence_transformers"):
        assert forbidden not in source


def test_the_prompts_live_as_jinja_templates() -> None:
    base = REPO_ROOT / "app" / "prompts" / "agentic_estimation" / "v1"

    assert (base / "system.j2").is_file()
    assert (base / "final_instruction.j2").is_file()


def test_no_python_file_builds_the_system_prompt_inline() -> None:
    """Prompt text comes from the loader, never an f-string (prompt law)."""
    for path in AGENTIC.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "f\"You are an estimation agent" not in source
        assert '"You are an estimation agent' not in source


def _walk_objects(schema):
    """Yield every object-level JSON schema dict inside ``parameters``."""
    params = schema.get("parameters", {})
    stack = [params]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("type") == "object":
            yield node
        for value in node.get("properties", {}).values():
            stack.append(value)
        items = node.get("items")
        if isinstance(items, dict):
            stack.append(items)


def test_every_tool_schema_is_flat_and_strict() -> None:
    for schema in TOOL_SCHEMAS:
        assert schema["type"] == "function"
        # FLAT: name at the top level, not nested under a "function" key.
        assert "name" in schema
        assert "function" not in schema
        assert schema.get("strict") is True


def test_every_object_level_forbids_additional_properties() -> None:
    for schema in TOOL_SCHEMAS:
        for node in _walk_objects(schema):
            assert node.get("additionalProperties") is False, schema["name"]


def test_importing_the_loop_pulls_no_provider_client() -> None:
    """A subprocess is the only honest check: this interpreter may have imported it."""
    code = "import app.generation.agentic.agent_loop, sys; " \
           "print('openai' in sys.modules)"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip() == "False", result.stderr
