"""The session-15 container failure modes, pinned (both halves of every lesson).

`exercises/session-15/failure_modes/` holds five minimal reproductions of what breaks when
you containerise the system. They are teaching artifacts, so each is pinned by asserting
BOTH halves: the fixture still contains its defect, and the real shipped file does not.

No Docker, no network — only YAML and text.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "exercises" / "session-15" / "failure_modes"
REAL_COMPOSE = ROOT / "docker-compose.yml"
REAL_DOCKERFILE = ROOT / "Dockerfile"
ENV_EXAMPLE = ROOT / ".env.example"


def _fixture(name: str) -> str:
    path = FIXTURES / name
    assert path.is_file(), f"missing failure-mode fixture: {path}"
    return path.read_text(encoding="utf-8")


def _fixture_yaml(name: str) -> dict:
    return yaml.safe_load(_fixture(name))


@pytest.fixture(scope="module")
def real_compose() -> dict:
    return yaml.safe_load(REAL_COMPOSE.read_text(encoding="utf-8"))


def test_all_five_fixtures_and_their_readme_are_present() -> None:
    expected = {
        "01-image-does-not-build.Dockerfile",
        "02-wrong-boot-order.yml",
        "03-localhost-vs-service-name.yml",
        "04-ports-leak.yml",
        "05-token-mismatch.env",
        "README.md",
    }
    present = {p.name for p in FIXTURES.iterdir() if p.is_file()}
    assert expected <= present, expected - present


# --------------------------------------------------------------------------- #
# #1 the image copies source above the dependency install                     #
# --------------------------------------------------------------------------- #
def _dockerfile_instructions(path: Path) -> list[str]:
    """Instruction lines only — comments may legitimately mention the command they explain."""
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_the_broken_dockerfile_copies_source_before_syncing() -> None:
    instructions = _dockerfile_instructions(FIXTURES / "01-image-does-not-build.Dockerfile")
    joined = "\n".join(instructions)
    assert joined.index("COPY app/") < joined.index("uv sync")


def test_the_real_dockerfile_syncs_before_copying_the_app() -> None:
    instructions = _dockerfile_instructions(REAL_DOCKERFILE)
    joined = "\n".join(instructions)
    assert joined.index("uv sync") < joined.index("COPY app/")


# --------------------------------------------------------------------------- #
# #2 depends_on without a health condition                                    #
# --------------------------------------------------------------------------- #
def test_the_broken_compose_waits_for_creation_not_readiness() -> None:
    services = _fixture_yaml("02-wrong-boot-order.yml")["services"]
    # The short form is a list, and carries no `condition`.
    assert isinstance(services["streamlit"]["depends_on"], list)


def test_the_real_compose_waits_for_health(real_compose) -> None:
    depends = real_compose["services"]["streamlit"]["depends_on"]
    assert depends["api"]["condition"] == "service_healthy"


# --------------------------------------------------------------------------- #
# #3 localhost instead of the service name                                    #
# --------------------------------------------------------------------------- #
def test_the_broken_compose_points_the_client_at_localhost() -> None:
    services = _fixture_yaml("03-localhost-vs-service-name.yml")["services"]
    assert "localhost" in services["streamlit"]["environment"]["ESTIMATOR_API_BASE_URL"]


def test_the_real_compose_uses_the_service_name(real_compose) -> None:
    url = real_compose["services"]["streamlit"]["environment"]["ESTIMATOR_API_BASE_URL"]
    assert url == "http://api:8000"


# --------------------------------------------------------------------------- #
# #4 the API publishes its port                                              #
# --------------------------------------------------------------------------- #
def test_the_broken_compose_publishes_the_api_port() -> None:
    services = _fixture_yaml("04-ports-leak.yml")["services"]
    assert services["api"]["ports"]


def test_the_real_compose_publishes_only_the_ui(real_compose) -> None:
    publishers = {name for name, svc in real_compose["services"].items() if svc.get("ports")}
    assert publishers == {"streamlit"}, publishers


# --------------------------------------------------------------------------- #
# #5 two different token values                                              #
# --------------------------------------------------------------------------- #
def test_the_broken_env_has_two_different_token_values() -> None:
    text = _fixture("05-token-mismatch.env")
    values = [
        line.split("=", 1)[1]
        for line in text.splitlines()
        if line.startswith(("API_SERVICE_TOKEN_API=", "AI_SERVICE_TOKEN_UI="))
    ]
    assert len(values) == 2
    assert values[0] != values[1]


def test_the_real_env_example_declares_one_shared_token() -> None:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    token_lines = [line for line in text.splitlines() if line.startswith("AI_SERVICE_TOKEN=")]
    assert len(token_lines) == 1, token_lines


# --------------------------------------------------------------------------- #
# The boundary invariant both files must keep                              #
# --------------------------------------------------------------------------- #
def test_the_real_image_copies_every_client_module() -> None:
    text = REAL_DOCKERFILE.read_text(encoding="utf-8")
    for module in (
        "streamlit_app_loader.py",
        "streamlit_agent_tab.py",
        "streamlit_graph_tab.py",
        "streamlit_live_graph_tab.py",
        "streamlit_rag_tab.py",
        "streamlit_supervisor_tab.py",
    ):
        assert module in text, module
