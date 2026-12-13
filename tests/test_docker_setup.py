"""The container boundary (spec 031, Tracks A0 + A1), pinned as data.

`docker compose up` must still give a working UI on `localhost:8501`, but the API must no
longer be reachable from the host, and the images must be self-contained. Those are
properties of two YAML files and one Dockerfile, so they are pinned by reading those files
— no Docker daemon, no network.

The one rule that is easy to get wrong: **one image serves both services**, so a
`HEALTHCHECK` in the Dockerfile would run inside the Streamlit container and probe port 8000
there. Probes must be declared per service in compose.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
STRICT = ROOT / "docker-compose.yml"
DEV = ROOT / "docker-compose.dev.yml"
DOCKERFILE = ROOT / "Dockerfile"
ENTRYPOINT = ROOT / "docker-entrypoint.sh"


def _compose(path: Path) -> dict:
    assert path.is_file(), f"missing {path.name}"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def strict() -> dict:
    return _compose(STRICT)["services"]


@pytest.fixture(scope="module")
def dev() -> dict:
    return _compose(DEV)["services"]


# --------------------------------------------------------------------------- #
# The boundary — only the UI publishes a host port                            #
# --------------------------------------------------------------------------- #
def test_only_streamlit_publishes_a_host_port(strict) -> None:
    publishers = {name for name, svc in strict.items() if svc.get("ports")}
    assert publishers == {"streamlit"}, publishers


def test_the_api_has_no_ports_block(strict) -> None:
    """The check the exercise calls the one that matters: localhost:8000 must not answer."""
    assert "ports" not in strict["api"]


def test_the_databases_publish_nothing(strict) -> None:
    for name in ("postgres", "redis"):
        assert "ports" not in strict[name], name


def test_streamlit_keeps_its_public_port(strict) -> None:
    joined = " ".join(str(p) for p in strict["streamlit"]["ports"])
    assert "8501" in joined


# --------------------------------------------------------------------------- #
# Startup ordering — wait for READY, not for started                          #
# --------------------------------------------------------------------------- #
def test_api_waits_for_its_dependencies_to_be_healthy(strict) -> None:
    depends = strict["api"]["depends_on"]
    assert depends["redis"]["condition"] == "service_healthy"
    assert depends["postgres"]["condition"] == "service_healthy"


def test_streamlit_waits_for_the_api_to_be_healthy(strict) -> None:
    """The short `depends_on` form only waits for start, not for uvicorn to answer."""
    depends = strict["streamlit"]["depends_on"]
    assert depends["api"]["condition"] == "service_healthy"


def test_every_published_service_is_healthy_capable(strict) -> None:
    for name in ("api", "streamlit"):
        assert "healthcheck" in strict[name], name


def test_the_api_probe_hits_the_liveness_path(strict) -> None:
    probe = strict["api"]["healthcheck"]["test"]
    assert "health" in " ".join(str(p) for p in probe)


# --------------------------------------------------------------------------- #
# The UI still works — env_file and a writable exercises/                    #
# --------------------------------------------------------------------------- #
def test_streamlit_gets_the_env_file(strict) -> None:
    """Without it the token reaches the API but not the UI (no bind mount in the image)."""
    assert ".env" in strict["streamlit"]["env_file"]


def test_streamlit_can_write_run_bundles(strict) -> None:
    """The tabs write under exercises/*/runs/, resolved from the module's own directory."""
    volumes = strict["streamlit"].get("volumes") or []
    assert any("exercises" in str(v) for v in volumes), volumes


def test_the_api_does_not_need_a_bind_mount(strict) -> None:
    """Self-contained: the image carries app/, alembic/, scripts/ and data/."""
    volumes = strict["api"].get("volumes") or []
    assert not any(str(v).startswith(".:") or str(v) == "." for v in volumes), volumes


# --------------------------------------------------------------------------- #
# The dev override restores what the strict file removes                     #
# --------------------------------------------------------------------------- #
def test_the_dev_override_publishes_the_api(dev) -> None:
    joined = " ".join(str(p) for p in dev["api"]["ports"])
    assert "8000" in joined


def test_the_dev_override_mounts_the_source(dev) -> None:
    volumes = dev["api"]["volumes"]
    assert any(str(v).startswith(".") for v in volumes), volumes


def test_the_dev_override_enables_reload(dev) -> None:
    assert "--reload" in str(dev["api"].get("command", ""))


def test_the_dev_override_publishes_the_databases(dev) -> None:
    assert dev["postgres"].get("ports")
    assert dev["redis"].get("ports")


# --------------------------------------------------------------------------- #
# The UI is an HTTP client — it must NOT run migrations                       #
# --------------------------------------------------------------------------- #
# Caught on a real `docker compose up`: both services run the same image, so both inherit
# the ENTRYPOINT. `api` gets DATABASE_URL and migrates Postgres; `streamlit` did NOT, so
# `alembic upgrade head` fell back to the SQLite default at `/srv/app/var/estimator.db`,
# which the image does not contain (`var/` is in .dockerignore). The UI crash-looped with
# "unable to open database file" and nothing served on 8501.
def test_streamlit_does_not_run_migrations(strict) -> None:
    env = strict["streamlit"].get("environment") or {}
    assert str(env.get("RUN_MIGRATIONS", "")).lower() == "false"


def test_the_api_does_run_migrations(strict) -> None:
    """The control: the one service with a database must still migrate."""
    env = strict["api"].get("environment") or {}
    assert str(env.get("RUN_MIGRATIONS", "true")).lower() != "false"


# --------------------------------------------------------------------------- #
# The image — self-contained, and no Dockerfile-level healthcheck            #
# --------------------------------------------------------------------------- #
def test_the_dockerfile_copies_every_client_module() -> None:
    """The loader plus its tab modules must be INSIDE the image, not only on a bind mount."""
    source = DOCKERFILE.read_text(encoding="utf-8")
    for module in (
        "streamlit_app_loader.py",
        "streamlit_app.py",
        "streamlit_app_estimation_api.py",
        "streamlit_agent_tab.py",
        "streamlit_graph_tab.py",
        "streamlit_live_graph_tab.py",
        "streamlit_rag_tab.py",
        "streamlit_supervisor_tab.py",
    ):
        assert module in source, f"Dockerfile never copies {module}"


def test_the_dockerfile_has_no_healthcheck() -> None:
    """One image, two services: a Dockerfile probe would fail inside Streamlit.

    Checked on the INSTRUCTION, not the word — a comment may legitimately explain why the
    probe is absent.
    """
    instructions = [
        line.strip()
        for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert not any(line.upper().startswith("HEALTHCHECK") for line in instructions)


def test_the_image_runs_the_entrypoint() -> None:
    source = DOCKERFILE.read_text(encoding="utf-8")
    assert "ENTRYPOINT" in source
    assert "docker-entrypoint.sh" in source


# --------------------------------------------------------------------------- #
# The entrypoint — migrations, an escape hatch, and PID-1 handover          #
# --------------------------------------------------------------------------- #
def test_the_entrypoint_exists_and_applies_migrations() -> None:
    assert ENTRYPOINT.is_file(), "missing docker-entrypoint.sh"
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert "alembic upgrade head" in text


def test_the_entrypoint_honours_run_migrations_false() -> None:
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert "RUN_MIGRATIONS" in text


def test_the_entrypoint_execs_so_sigterm_reaches_uvicorn() -> None:
    """Without exec the shell is PID 1 and `docker stop` never reaches the server."""
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert 'exec "$@"' in text


def test_the_strict_compose_no_longer_migrates_in_its_command(strict) -> None:
    """Migrations moved to the entrypoint so a plain `docker run` also gets a schema."""
    assert "alembic" not in str(strict["api"].get("command", ""))


# --------------------------------------------------------------------------- #
# The runs/ rule the docs already claimed                                    #
# --------------------------------------------------------------------------- #
def test_run_bundles_are_gitignored() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "exercises/*/runs/" in ignore
