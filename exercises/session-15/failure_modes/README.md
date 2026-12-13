# Session 15 — the five container failure modes, and the boundary they teach

Each fixture is a **minimal reproduction** of a mistake that stops a compose stack from
working. They are teaching artifacts, so each is pinned by `tests/test_failure_modes_s15.py`,
which asserts **both halves**: the fixture still contains its defect, and the real file does
not. A fixture that silently loses its defect teaches nothing.

| # | Fixture | Symptom | What the real file does |
|---|---------|---------|-------------------------|
| 1 | `01-image-does-not-build.Dockerfile` | Source is copied before dependencies are installed, so every code edit reinstalls torch | `Dockerfile` copies `pyproject.toml`/`uv.lock` first, then syncs, then copies code |
| 2 | `02-wrong-boot-order.yml` | Plain `depends_on` waits for *started*, not *ready*; the first request races the API | `docker-compose.yml` uses `condition: service_healthy` |
| 3 | `03-localhost-vs-service-name.yml` | The client points at `localhost`, which inside a container is itself, not the API | `ESTIMATOR_API_BASE_URL: http://api:8000` |
| 4 | `04-ports-leak.yml` | The API publishes `8000:8000`, so the security boundary is fiction | `api` has no `ports:` |
| 5 | `05-token-mismatch.env` | Two services hold different token values, so every call 401s | one `AI_SERVICE_TOKEN`, read by both sides |

None of these needs Docker to inspect: the tests parse the YAML/text and compare it with the
shipped files.
