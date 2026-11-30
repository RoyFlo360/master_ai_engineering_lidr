#!/usr/bin/env python3
"""Generate the task-level historical corpus (Session 13).

Session 10's estimate is a module -> task breakdown, but the only corpus we had
is budget-component granularity (one chunk per budget component). The per-task
hours consensus (``app/generation/rag/task_hours.py``) needs historical evidence
at the *same* granularity: tasks with recorded hours.

This script synthesises realistic historical projects, each decomposed into
functional MODULES and, within each module, concrete TASKS with hours. Every
task becomes a :class:`BudgetComponent` tagged with its module inside its
description, so the existing structural chunker emits one chunk per task. The
generation is fully offline and DETERMINISTIC (seeded): re-running with the same
seed yields byte-identical JSON, and the idempotent ingest (unique
``source_path``) never duplicates.

Usage::

    # write data/task_corpus.json only (review before ingesting)
    uv run python scripts/build_task_corpus.py --generate-only

    # generate + ingest into Postgres (needs OPENAI_API_KEY for embeddings)
    docker compose exec api uv run python scripts/build_task_corpus.py --ingest

    # from the host with the API on localhost:8000
    uv run python scripts/build_task_corpus.py --ingest

Wipe the corpus anytime (it is opt-in, tagged by document_type)::

    DELETE FROM documents WHERE document_type = 'historical_task_breakdown';
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_OUT = REPO_ROOT / "data" / "task_corpus.json"
DEFAULT_SEED = 1300
DEFAULT_BUDGETS = 14
DOCUMENT_TYPE = "historical_task_breakdown"
#: The chunk type every component of this corpus is ingested under. The store
#: constant lives in ``repository.HISTORICAL_TASK``; this literal is asserted
#: equal to it by ``tests/test_task_corpus.py`` so the two cannot drift.
CHUNK_TYPE = "historical_task"

SECTORS = ("finance", "ecommerce", "healthcare", "industrial")
COUNTRIES = ("Spain", "Portugal", "Mexico", "Chile", "Colombia")
MAIN_TECH = ("Python + FastAPI", "Node.js + NestJS", "Java + Spring", "Go + gRPC")

#: (module name, category hint, [ (task name, base hours) ... ])
MODULES: tuple[tuple[str, str, tuple[tuple[str, int], ...]], ...] = (
    (
        "Authentication and Authorization",
        "backend",
        (
            ("Login and session management", 40),
            ("Role-based access control", 32),
            ("Password reset flow", 16),
            ("Single sign-on (OIDC)", 48),
        ),
    ),
    (
        "Customer API",
        "backend",
        (
            ("REST endpoints for customer profile", 36),
            ("Pagination, filtering and sorting", 20),
            ("OpenAPI documentation", 12),
            ("Rate limiting and quotas", 18),
        ),
    ),
    (
        "Mobile App",
        "mobile",
        (
            ("Onboarding and sign-up screens", 44),
            ("Offline cache and sync", 52),
            ("Push notifications", 24),
        ),
    ),
    (
        "Reporting Dashboard",
        "analytics",
        (
            ("KPI charts and widgets", 40),
            ("CSV and PDF export", 22),
            ("Scheduled email reports", 26),
        ),
    ),
    (
        "ERP Integration",
        "integration",
        (
            ("Invoice synchronisation", 56),
            ("Inventory webhooks", 34),
            ("Retry and dead-letter queue", 28),
        ),
    ),
    (
        "Billing",
        "backend",
        (
            ("Subscription plans and entitlements", 38),
            ("Payment provider checkout", 46),
            ("Invoice PDF generation", 22),
        ),
    ),
    (
        "Search",
        "backend",
        (
            ("Full-text search index", 30),
            ("Faceted filters", 26),
            ("Relevance tuning and ranking", 24),
        ),
    ),
    (
        "Notifications",
        "integration",
        (
            ("Transactional email", 18),
            ("SMS gateway", 20),
            ("In-app inbox", 28),
        ),
    ),
)

COMPLEXITY = ("low", "medium", "high")
PROJECT_SUMMARIES = (
    "Multi-tenant SaaS for fleet logistics",
    "B2B marketplace for industrial spare parts",
    "Patient intake and scheduling platform",
    "Retail loyalty and checkout system",
    "Field-service management for utilities",
    "Subscription streaming backend",
)


def _slug(text: str) -> str:
    """Lower-case, hyphenated identifier fragment (letters and digits only)."""
    cleaned = [ch if ch.isalnum() else "-" for ch in text.lower()]
    return "".join(cleaned).strip("-").replace("--", "-")


def generate_corpus(*, seed: int = DEFAULT_SEED, budgets: int = DEFAULT_BUDGETS) -> list[dict]:
    """Return ``budgets`` deterministic historical budgets as plain dicts.

    Each task is a ``BudgetComponent`` whose description names its module, so a
    ``historical_task`` chunk embeds the module+tasks vocabulary that
    ``compose_task_search_text`` searches with.
    """
    rng = random.Random(seed)
    corpus: list[dict] = []
    for index in range(budgets):
        sector = SECTORS[index % len(SECTORS)]
        year = 2021 + (index % 5)
        summary = PROJECT_SUMMARIES[index % len(PROJECT_SUMMARIES)]
        budget_id = f"TASK-{year}-{index + 1:04d}"
        size_factor = round(0.8 + rng.random() * 0.6, 2)

        chosen = rng.sample(MODULES, k=min(len(MODULES), 3 + index % 3))
        components: list[dict] = []
        for module_name, category, tasks in chosen:
            for task_name, base_hours in tasks:
                if rng.random() < 0.12:  # not every task appears in every project
                    continue
                jitter = round(base_hours * size_factor * (0.85 + rng.random() * 0.3))
                hours = max(2, int(jitter))
                components.append(
                    {
                        "component_id": f"{_slug(module_name)}::{_slug(task_name)}",
                        "name": task_name,
                        "description": (
                            f"{task_name} within the {module_name} module ({category})."
                        ),
                        "tech_stack": ["Python", "PostgreSQL"] if category == "backend" else [category.title()],
                        "estimated_hours": hours,
                        "complexity": COMPLEXITY[hours // 20 % len(COMPLEXITY)],
                        "dependencies": [],
                    }
                )

        corpus.append(
            {
                "budget_id": budget_id,
                "client_metadata": {
                    "name": f"Client {index + 1:02d}",
                    "sector": sector,
                    "country": COUNTRIES[index % len(COUNTRIES)],
                },
                "project_summary": f"{summary} (#{index + 1})",
                "main_technology": MAIN_TECH[index % len(MAIN_TECH)],
                "year": year,
                "total_estimated_hours": sum(c["estimated_hours"] for c in components),
                "components": components,
            }
        )
    return corpus


def write_corpus(corpus: list[dict], out: Path) -> int:
    """Write the corpus as JSON and return the number of task chunks it yields."""
    payload = {
        "document_type": DOCUMENT_TYPE,
        "chunk_type": CHUNK_TYPE,
        "seed": DEFAULT_SEED,
        "budgets": corpus,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return sum(len(budget["components"]) for budget in corpus)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate and ingest the Session-13 task corpus.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Where to write task_corpus.json.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Deterministic seed.")
    parser.add_argument("--budgets", type=int, default=DEFAULT_BUDGETS, help="How many budgets.")
    parser.add_argument("--generate-only", action="store_true", help="Write the JSON; do not ingest.")
    parser.add_argument("--ingest", action="store_true", help="Generate then POST each budget to /embeddings/ingest.")
    parser.add_argument(
        "--base-url", default="http://localhost:8000", help="API base URL for --ingest."
    )
    return parser


def _ingest(corpus: list[dict], *, base_url: str, out: Path) -> int:
    """POST each budget through the real ingest path. Returns budgets ingested."""
    import httpx

    from app.embedding_pipeline.schemas import Budget

    ingested = 0
    with httpx.Client(base_url=base_url, timeout=120.0) as client:
        for budget in corpus:
            # Validate before sending so an invalid generated row fails here, not
            # as an opaque 422 on the far side.
            Budget.model_validate(budget)
            source_path = f"task-corpus::{budget['budget_id']}"
            response = client.post(
                "/embeddings/ingest",
                json={
                    "source_path": source_path,
                    "document_type": DOCUMENT_TYPE,
                    "content": budget,
                },
            )
            if response.status_code == 409:
                print(f"  {source_path}: already ingested")
                continue
            response.raise_for_status()
            ingested += 1
            print(f"  {source_path}: {response.json()['chunks_created']} chunks")
    print(f"ingested {ingested} budgets from {out}")
    return ingested


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out = Path(args.out)
    corpus = generate_corpus(seed=args.seed, budgets=args.budgets)
    chunks = write_corpus(corpus, out)
    print(f"wrote {len(corpus)} budgets / {chunks} tasks to {out} (seed {args.seed})")
    if args.generate_only:
        return 0
    if not args.ingest:
        print("nothing ingested (pass --ingest or --generate-only)", file=sys.stderr)
        return 0
    _ingest(corpus, base_url=args.base_url, out=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
