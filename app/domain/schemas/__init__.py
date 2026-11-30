"""Shared contract layer (Session 13).

Holds models that two packages must agree on without either importing the other.
The agent trace is the first: ``app.generation.agentic`` produces it and
``app.generation.rag`` schemas carry it, so it cannot live in either sibling.
"""
