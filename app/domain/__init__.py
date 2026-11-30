"""Composition layer (Session 13).

Two conductors live here, both of which **compose** packages rather than belong to
one of them:

* ``app.domain.agent_estimation`` — wires the ``agentic`` loop to ``rag``'s
  retrieval and per-task consensus (Session 12 live parity).
* ``app.domain.graph`` — expresses the estimation flow as a LangGraph
  ``StateGraph`` (Session 13).

``app/domain/`` exists so these conductors do not have to import one ``generation``
sibling from inside another (``rules/development.md``: ``generation/rag`` never
imports ``generation/agentic``). Shared *contracts* — not code — live in
``app.domain.schemas``.
"""
