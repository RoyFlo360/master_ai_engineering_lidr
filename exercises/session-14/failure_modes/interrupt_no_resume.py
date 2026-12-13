"""Failure mode #3 — ``interrupt()`` pauses, but the resume starts a NEW run.

SYMPTOM (live): the gate pauses, the human "resumes", and the run either restarts from
the beginning or 404s. The paused run stays stuck in the checkpointer forever and a
second run is created alongside it.

CAUSE: the resume used a DIFFERENT ``thread_id`` from the start. LangGraph resumes by
loading the checkpoint for a thread id; a different id has no checkpoint to load, so the
resume is really a fresh ``ainvoke`` and the paused run is orphaned.

FIX (str_replace on screen): derive the thread id from the estimation id ONCE, with a
per-flow prefix, and use the same value for start and resume —
``f"s14:{estimation_id}"``. That prefix is also what keeps the supervisor's thread from
colliding with the live graph's ``s13l:`` thread on the one shared checkpointer.
"""

from __future__ import annotations

import asyncio

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from typing_extensions import TypedDict


class PauseState(TypedDict, total=False):
    value: int
    decided: bool


def _gate(state: PauseState) -> dict:
    answer = interrupt({"ask": "approve?", "value": state.get("value")})
    return {"decided": bool(answer), "value": state.get("value", 0) + 1}


def _build():
    builder = StateGraph(PauseState)
    builder.add_node("gate", _gate)
    builder.add_edge(START, "gate")
    builder.add_edge("gate", END)
    return builder.compile(checkpointer=MemorySaver())


def thread_id_for(estimation_id: str, *, broken: bool = False) -> str:
    """The ONE place a thread id is derived.

    ``broken=True`` reproduces the defect: a fresh id on each call, so a resume cannot
    find the checkpoint the pause wrote.
    """
    if broken:
        return f"s14:{estimation_id}:{id(object())}"
    return f"s14:{estimation_id}"


async def run(estimation_id: str, *, broken: bool = False) -> dict:
    """Pause, then resume. Returns a small report of what actually happened."""
    graph = _build()
    start_thread = thread_id_for(estimation_id, broken=broken)

    # 1) Start: runs to the interrupt and pauses.
    await graph.ainvoke(
        {"value": 0}, {"configurable": {"thread_id": start_thread}}
    )

    # 2) Resume from the SAME checkpoint.
    resume_thread = thread_id_for(estimation_id, broken=broken)
    snapshot = await graph.aget_state({"configurable": {"thread_id": resume_thread}})
    resumed = bool(snapshot.next)
    if not resumed:
        return {"resumed": False, "reason": "no checkpoint on the resume thread"}

    from langgraph.types import Command

    out = await graph.ainvoke(Command(resume=True), {"configurable": {"thread_id": resume_thread}})
    return {"resumed": True, "value": out.get("value"), "decided": out.get("decided")}


if __name__ == "__main__":  # pragma: no cover - teaching demo
    print("fixed: ", asyncio.run(run("e1")))
    print("broken:", asyncio.run(run("e1", broken=True)))
