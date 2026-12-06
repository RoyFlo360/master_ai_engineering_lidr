"""Live per-agent activity feed for the live graph (Track L).

The run normally executes to the next human gate inside one blocking ``ainvoke``, so
nothing about *which agent did what* reaches a client until it finishes. The streaming
endpoints drive the graph with ``astream(..., stream_mode="updates")`` and append one
short, human-readable line per finished node here.

Two interchangeable backends behind one contract (``reset`` / ``append`` / ``read``),
mirroring ``app.generation.rag.idempotency``:

* **Redis** when a client is supplied — a list ``graph:activity:{id}``, shared across
  workers.
* **In-process dict** otherwise — so tests and single-process dev work without Redis.

``describe_node`` is a PURE function: node name + its state update → the didactic
line(s). It reads the fields each agent already produces. It never raises — an
unknown shape degrades to a generic line — because it runs inside the streaming loop.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

import structlog

log = structlog.get_logger()

_KEY_PREFIX = "graph:activity:"
_TTL_SECONDS = 60 * 60 * 6

#: LangGraph node function name → the stable key a UI groups by, and its label.
_NODE_KEYS: dict[str, str] = {
    "classifier_agent": "classifier",
    "structure_agent": "structure",
    "human_gate_structure": "gate_structure",
    "estimate_task_hours": "hours",
    "recover_and_handover": "recover",
    "analysis_agent": "analysis",
    "human_gate_analysis": "gate_analysis",
    "proposal_agent": "proposal",
}

_NODE_LABELS: dict[str, str] = {
    "classifier": "Classifier",
    "structure": "Structure",
    "gate_structure": "Gate 1",
    "hours": "Hours",
    "recover": "Recover",
    "analysis": "Analysis",
    "gate_analysis": "Gate 2",
    "proposal": "Proposal",
}


def _line(node: str, message: str) -> dict[str, Any]:
    key = _NODE_KEYS.get(node, node)
    return {"node": key, "label": _NODE_LABELS.get(key, key), "message": message}


def describe_node(node_name: str, update: Any) -> list[dict[str, Any]]:
    """One didactic line (or several) for a finished node's update. Never raises.

    The fan-out yields one update per parallel task, so ``estimate_task_hours`` maps
    its (one-element) list to one line; an update with no recognisable field still
    yields a generic line for a known node, and an unknown node yields nothing.
    """
    if node_name not in _NODE_KEYS:
        return []

    values = update if isinstance(update, dict) else {}
    try:
        if node_name == "classifier_agent":
            return [_line(node_name, f"Complexity: {values.get('complexity', '?')}")]
        if node_name == "structure_agent":
            structure = values.get("structure") or {}
            modules = structure.get("modules") or []
            tasks = sum(len(m.get("tasks") or []) for m in modules)
            return [_line(node_name, f"{len(modules)} modules, {tasks} tasks proposed")]
        if node_name == "human_gate_structure":
            modules = values.get("approved_modules") or []
            return [_line(node_name, f"{len(modules)} modules approved")]
        if node_name == "estimate_task_hours":
            rows = values.get("task_hours") or []
            if not rows:
                return [_line(node_name, "no task hours returned")]
            row = rows[0]
            if row.get("has_match"):
                message = f"{row.get('task')}: {row.get('estimated_hours')}h"
            else:
                message = f"{row.get('task')}: no analogue"
            return [_line(node_name, message)]
        if node_name == "recover_and_handover":
            estimate = values.get("estimate") or {}
            return [
                _line(
                    node_name,
                    f"{estimate.get('total_hours')}h total "
                    f"(confidence {estimate.get('confidence')})",
                )
            ]
        if node_name == "analysis_agent":
            report = values.get("analysis_report") or {}
            ratio = report.get("grounded_task_ratio")
            ratio_text = f"{ratio:.0%} grounded" if isinstance(ratio, (int, float)) else "?"
            return [
                _line(
                    node_name,
                    f"{report.get('overall_confidence', '?')} confidence, {ratio_text}",
                )
            ]
        if node_name == "human_gate_analysis":
            return [_line(node_name, f"Status: {values.get('status') or '?'}")]
        if node_name == "proposal_agent":
            proposal = values.get("proposal") or {}
            return [_line(node_name, f"Proposal: {proposal.get('title') or 'drafted'}")]
    except Exception as exc:  # noqa: BLE001 — the feed must never break the stream.
        log.warning("graph_activity_describe_failed", node=node_name, error=str(exc)[:160])
        return [_line(node_name, "update (undescribable)")]
    return [_line(node_name, "update")]


class GraphActivityLog:
    """Per-run activity storage: Redis when a client is given, else in-process."""

    def __init__(self, redis: Any = None) -> None:
        self._redis = redis
        self._local: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings=None) -> "GraphActivityLog":
        """Redis-backed when ``REDIS_URL`` connects; degrades to in-process, never raises."""
        from app.config import get_settings

        settings = settings or get_settings()
        client = None
        try:
            import redis

            client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
            client.ping()
        except Exception as exc:  # noqa: BLE001 — activity is a nicety, not a dependency.
            log.info("graph_activity_local_only", error=str(exc)[:120])
            client = None
        return cls(redis=client)

    def _key(self, estimation_id: str) -> str:
        return f"{_KEY_PREFIX}{estimation_id}"

    def reset(self, estimation_id: str) -> None:
        if self._redis is not None:
            try:
                self._redis.delete(self._key(estimation_id))
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("graph_activity_reset_failed", error=str(exc)[:120])
        with self._lock:
            self._local[estimation_id] = []

    def append(self, estimation_id: str, *, node: str, label: str, message: str) -> None:
        entry = {
            "node": node,
            "label": label,
            "message": message,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if self._redis is not None:
            try:
                key = self._key(estimation_id)
                entry["seq"] = self._redis.rpush(key, json.dumps(entry)) - 1
                self._redis.expire(key, _TTL_SECONDS)
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("graph_activity_append_failed", error=str(exc)[:120])
        with self._lock:
            bucket = self._local.setdefault(estimation_id, [])
            entry["seq"] = len(bucket)
            bucket.append(entry)

    def read(self, estimation_id: str) -> list[dict[str, Any]]:
        if self._redis is not None:
            try:
                raw = self._redis.lrange(self._key(estimation_id), 0, -1)
                return [json.loads(item) for item in raw]
            except Exception as exc:  # noqa: BLE001
                log.warning("graph_activity_read_failed", error=str(exc)[:120])
        with self._lock:
            return [dict(entry) for entry in self._local.get(estimation_id, [])]
