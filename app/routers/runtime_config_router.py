"""``GET/PUT /api/v1/config/retrieval`` — the runtime quality-stage toggles (Session 12).

Reads and writes the Redis-backed overrides defined in ``app.runtime_config``. An
unknown key or an out-of-range number is a 422; a Redis read failure degrades to
``Settings`` instead of erroring.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.runtime_config import BOOLEAN_KEYS, NUMERIC_KEYS, effective_config, update_config

router = APIRouter(prefix="/api/v1/config", tags=["config"])


class RetrievalConfigView(BaseModel):
    """The effective value of every toggle."""

    model_config = {"extra": "allow"}


class RetrievalConfigUpdate(BaseModel):
    """Only the keys a caller may change; unknown keys are rejected by the route."""

    model_config = {"extra": "forbid"}

    hallucination_gate_enabled: bool | None = None
    augmentation_enabled: bool | None = None
    augmentation_compress: bool | None = None
    augmentation_reorder: bool | None = None
    synthesis_enabled: bool | None = None
    hallucination_numeric_tolerance: float | None = None


@router.get("/retrieval", response_model=dict)
def get_retrieval_config() -> dict:
    return effective_config()


@router.put("/retrieval", response_model=dict)
def put_retrieval_config(update: RetrievalConfigUpdate) -> dict:
    changes = update.model_dump(exclude_none=True)

    for key, value in changes.items():
        allowed_booleans = key in BOOLEAN_KEYS
        if key in NUMERIC_KEYS:
            low, high = NUMERIC_KEYS[key]
            if not (low <= float(value) <= high):
                raise HTTPException(
                    status_code=422,
                    detail=f"{key} must be between {low} and {high}.",
                )
        elif not allowed_booleans:
            raise HTTPException(status_code=422, detail=f"Unknown toggle {key!r}.")

    return update_config(changes)
