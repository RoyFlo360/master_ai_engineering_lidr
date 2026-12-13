#!/usr/bin/env python
"""The cross-layer contract check (spec 031, Track B3).

Asserts that every route the Streamlit clients call actually exists in the API's OpenAPI
document, with the right verb.

Why this is a *contract* check and not just another unit test: the API and its clients are
deployed from one image but developed against two moving surfaces. Nothing stops someone
renaming an endpoint, keeping the API's own suite green, and only discovering at runtime
that a tab now 404s. This closes that gap without a server and without network — it imports
the FastAPI app and reads the schema generated from the very same models that serve traffic.

Usage::

    uv run python scripts/check_contract.py
    uv run python scripts/check_contract.py --contract docs/contract/streamlit-consumed-routes.json

Exit code 0 when every route resolves, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTRACT = REPO_ROOT / "docs" / "contract" / "streamlit-consumed-routes.json"

# Run as `python scripts/check_contract.py`, so `app` is importable from the repo root.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def load_openapi() -> dict:
    """Import the app and render its OpenAPI schema. No server, no network."""
    from app.main import app

    return app.openapi()


def check(contract_path: Path) -> int:
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    schema = load_openapi()
    paths = schema.get("paths", {})

    failures: list[str] = []
    checked = 0

    for route in contract["routes"]:
        path, method, client = route["path"], route["method"].lower(), route["client"]
        checked += 1
        if path not in paths:
            failures.append(f"{client}: {method.upper()} {path} -- path absent from OpenAPI")
        elif method not in paths[path]:
            failures.append(f"{client}: {method.upper()} {path} -- verb absent from OpenAPI")

    if failures:
        print("Contract FAILED:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print(f"Contract OK -- {checked} checks passed ({len(contract['routes'])} consumed routes).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the client-to-API route contract.")
    parser.add_argument("--contract", default=str(DEFAULT_CONTRACT), help="Contract JSON path.")
    args = parser.parse_args(argv)
    return check(Path(args.contract))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
