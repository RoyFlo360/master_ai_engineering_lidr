# 031 — Session 15: the container boundary, the service token, and the S14-live variants

- **Status:** Implemented (2026-12-13)
- **Date:** 2026-12-13
- **Scope:** `app/middleware/service_token.py` (new), `app/http_auth.py` (new),
  `app/health.py` (new), `app/config.py` (`AI_SERVICE_TOKEN` + three `SUPERVISOR_*`
  live keys), `app/main.py` (middleware registration, health router, supervisor graph
  flags), `app/domain/graph/supervisor/{sandbox,competition}.py` (new), `agents.py`,
  `gate.py`, `state.py`, `build.py`, `app/domain/graph/schemas.py`
  (`EstimateProposal`, `SynthesizedEstimate`), `app/prompts/graph_agents/v1/competition_*.j2`
  (new), `streamlit_*.py` (the token header at every call site), `docker-compose.yml`
  (rewritten: strict boundary), `docker-compose.dev.yml` (new), `Dockerfile`,
  `docker-entrypoint.sh` (new), `.github/workflows/ci.yml` (new),
  `scripts/{check_contract,smoke_test}.py` (new),
  `docs/contract/streamlit-consumed-routes.json` (new), `exercises/session-14/`
  (failure modes + edge cases), `exercises/session-15/` (new kit)
- **Supersedes / Superseded by:** builds on spec 030; the S14-live variants it
  deliberately excluded are absorbed here, on the operator's instruction

## Problem

Two things, one session.

**The container boundary.** Until Session 15 the stack was reproducible on one machine but
not deployable anywhere: `api` published `8000:8000` so the "internal" service was reachable
from the host, nothing authenticated any route (there is no `X-API-Key` anywhere in `app/`),
migrations lived in the compose `command:` where a plain `docker run` cannot reach them, and
the image did not contain `streamlit_app_loader.py` or its six tab modules — so the UI only
worked through a bind mount that a cloud deploy does not have.

**The S14-live variants.** Spec 030 shipped the supervisor with the competition pattern and
sandboxed writes recorded as out of scope, following the Session-14 brief. The operator asked
for them here, so they land in this spec and the reversal is stated rather than implied.

## Goals

- **Track 0.** The S14-live material, off by default: `competition.py` (two estimators +
  pure `compute_divergence` + a synthesizer that returns a range), `sandbox.py`
  (grants with risk, `guard_action`, `execute_guarded`, a side-effect-free sink),
  `persistence_agent`, the fourth gate trigger, `SUPERVISOR_COMPETITION_ENABLED`,
  `SUPERVISOR_DIVERGENCE_PENALTY`, `SUPERVISOR_PERSISTENCE_ENABLED`, and the three
  failure-mode demos plus three edge-case transcripts.
- **Track A.** A strict root compose in which **only the UI publishes a port**, a dev
  override that restores the old ergonomics, self-contained images with migrations in an
  entrypoint, and a `X-Service-Token` middleware that is blank-disabled and exempt for the
  probes and the docs.
- **Track B.** A readiness probe that checks the database and Redis, a CI workflow that lints,
  tests and checks the route contract, a standard-library smoke script whose billed path is
  opt-in, and the five container failure modes as guarded fixtures.

## Non-goals

- EC2, Caddy, TLS and the systemd unit. They need an AWS account, a domain and credentials.
- A registry build/push, and `dependabot.yml`.
- The `session_15_live` remap of existing 500s to 503. That is a contract change with its
  own spec; the codes stay where `AGENTS.md` and the tests pin them.
- Splitting `postgres` into a separate `vector-db`. One database by design (spec 012).

## Decisions

| # | Decision | Why |
| --- | --- | --- |
| D1 | One image serves both services; healthchecks are per service in compose | A `HEALTHCHECK` in the Dockerfile would run inside the Streamlit container and probe port 8000 there (gotcha 114). Spec 028's single-image decision stands |
| D2 | The token is read from the root `.env` by both sides | One key, two readers: `Settings` on the API, `getenv` in the clients (gotcha 7's pattern). `.env.example` ships it blank, so a fresh clone runs with the guard off |
| D3 | A blank token DISABLES the guard | It wraps the whole app; defaulting it on would break the suite and every local `uv run uvicorn` |
| D4 | The token is read at CALL time, not import time | Otherwise eight modules would need `importlib.reload` in tests, which is fragile in a page that also imports Streamlit |
| D5 | The suite pins `AI_SERVICE_TOKEN` to an empty string, session-scoped | Deleting the key is not enough: `Settings` also reads the `.env` file, and an empty environment value is what overrides it (see `tests/test_conftest_isolation.py`) |
| D6 | `ruff` selects `E9,F63,F7,F82` only | The default set reports ~400 pre-existing findings; a gate that is red on day one gets disabled, not fixed |
| D7 | The smoke script's billed check is `--with-estimate`, off by default | The five free checks prove the deployment; the end-to-end call is opt-in |

## Evidence

- `uv run pytest -q` → **1722 passed, 25 skipped, 3 warnings** (baseline 1572 / 25).
- `uv run ruff check .` → clean.
- `uv run python scripts/check_contract.py` → `Contract OK -- 18 checks passed`.
- `app.openapi()` → **41 paths / 42 operations** (was 40 / 41; the readiness probe is the
  one addition).
- `docker compose config -q` and the two-file dev form → both exit 0.

## Deliberate differences from the reference

- No Rails layer, so no `business-backend/` and no `X-API-Key` inner layer. The token is the
  first and only auth layer here; the docs say so instead of implying parity.
- No multi-stage Dockerfile. Spec 028's single stage with the BuildKit uv cache mount is
  measured at 10 m 41 s → 31.7 s and 20.6 GB → 10.4 GB; the reference's build has neither.
- Four services, one pgvector. The reference's five split the database in two.

## Follow-ups

- Widen the `ruff` ruleset in its own commit once the style debt is paid.
- Re-run the mutation gate; the S14-live targets (`compute_divergence`, `guard_action`) are
  new pure decision logic and belong in `[tool.mutmut]`.
- No real pause-survives-an-API-restart run has been done for the S14-live variants.
