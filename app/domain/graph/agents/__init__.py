"""The Session-13 live agent package: specialist nodes behind a fixed topology.

Each agent is a pure ``state -> partial update`` function. The graph wiring, the
``Command`` handovers and the two ``interrupt()`` gates live in
``app/domain/graph/build.py`` and ``app/domain/graph/agents/gates.py``.

The pure bookkeeping helpers (``modules_from_structure``, ``flag_reason``,
``recompute_estimate_totals``, ``build_estimate``) live in ``_common.py`` and are
reused by the fan-out branch, the recovery join and the artifact report.
"""
