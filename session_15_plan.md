# Session 15 plan — Session-14-live parity first, then the container boundary, CI and the readiness probe

- **Status:** **APPROVED 2026-12-13 — all questions answered, nothing open.**
  Implementation has **not** started; the standing instruction is "do not code until
  the plan is approved". Say *go* and phase 0.0 begins. Track 0 ships first, as you
  asked, and the sandbox is implemented inside **spec 031**, not deferred to a later
  spec. The brief is `MISSING-session15.md` itself (no `instructions_session15.md`
  exists and none is needed).
- **Hard requirement you added 2026-12-13:** `docker compose up` must still give you
  the Streamlit UI on `localhost:8501` for manual testing, exactly as it does today.
  §2.3 makes that a verified property of the strict file, not a side effect.
- **Sources:**
  - `docs/instrucctions-missing/MISSING-session15.md` — the gap analysis, §0–§7 plus
    the appendix.
  - `docs/instrucctions-missing/MISSING-session15.md` — **the brief**, per your
    2026-12-13 answer: no `instructions_session15.md` exists and none is needed. Spec
    031 is written from this file. The reference's own
    `ai-service/exercises/session-15/README.md` (188 lines) and
    `example_run_compose.txt` (106 lines) were the source the gap analysis
    reconstructed it from, and remain the structural comparison only.
  - `session_14_plan.md` — the plan this one is shaped after.
- **Baseline (measured 2026-12-13):** branch `session-15-2026-09`, HEAD `d8163db`
  "Add session_14 files" (2026-12-07), tree clean.
  `uv run pytest -q` → **1572 passed, 25 skipped, 3 warnings in 83.49s**
  (25 skips = the `postgres`-marked tests, gated on `TEST_DATABASE_URL`).
  `uv run pytest -q tests/test_docs_links.py` → 21 passed.
  `app.openapi()` → **40 paths / 41 operations**. `uv lock` is current.
- **Reference freezes:**
  - `origin/session_14_live` @ `c5ab08b` "session_14_completed" (2026-07-27) —
    **Track 0** (ships first, your instruction): 24 files, +2023 / −10.
  - `origin/session_15` @ `8c69b72` "solved pre exercise session 15" (2026-07-29) —
    **Track A**: 8 files +694 / −49 outside the `estimator/`→`ai-service/` rename.
    Its parent **is** `c5ab08b` (`git log -1 --format=%p`), which is why Track 0 is a
    precondition of reading this session at all — not a Session-15 capability.
  - `origin/session_15_live` @ `50e9aad` (2026-08-20) — **Track B**: 47 files,
    +4206 / −25 excluding `estimator-web/` and `business-backend/`.
  - `origin/session_16[_live]`, `origin/session_17_live` — later sessions, not read
    beyond the commented TODO block at the bottom of their `ci.yml`.
  - `estimator-web/` and `business-backend/` excluded from every git command and every
    conclusion.

---

## 1. What the exercise settles — and what it does not

The reconstructed brief has three levels, a proof trace, and an explicit deferral:

| Level | Requirement | Reference artefact |
| --- | --- | --- |
| 1 | One command brings the stack up | `docker-compose.yml` (202), `docker-compose.dev.yml` (69) |
| 2 | Images are self-contained (`docker run` with no source tree) | `Dockerfile` (87), `docker-entrypoint.sh` (26) |
| 3 | The AI service is not reachable from the host and requires a token | compose `ports:` removed, `service_token.py` (115) |
| Proof | Five checks, run for real | `example_run_compose.txt` (106) |
| Deferred | The cloud deploy itself | `session_15_live` |

### 1.1 Answered by the exercise (do not re-open)

| # | Question | Resolution |
| --- | --- | --- |
| — | Migrations: compose or entrypoint? | **Entrypoint**, ending in `exec "$@"`, honouring `RUN_MIGRATIONS` |
| — | Token: middleware or per-route `Depends`? | **Middleware**, so a forgotten route cannot be unprotected |
| — | Token comparison | `secrets.compare_digest`, never `==` |
| — | `/health` and the docs under the token | **Exempt** — a Docker healthcheck cannot carry a secret |
| — | What a blank token does | **Disables the guard** (the opposite of an "on by default" layer) |
| — | `depends_on` form | `condition: service_healthy`, not the short form |
| — | Volume names | Stable on purpose — renaming one silently creates an empty volume and re-bills the corpus |

### 1.2 Answered by the repo itself (no decision needed)

| # | Question | Answer, with the reason |
| --- | --- | --- |
| 1 | Do we need the `estimator/` → `ai-service/` rename and the Rails service? | **No.** Our `app/` is already at the repo root and there is no Rails layer. The reference's 685-file rename is noise for us |
| 2 | Do we split `postgres` into `postgres` + `vector-db`? | **No.** One `pgvector/pgvector:pg16` (`docker-compose.yml:77–92`) holds `documents`/`chunks`, the ingestion tables and the checkpointer (spec 012, `alembic/0002`) |
| 3 | Is the reference's multi-stage Dockerfile the target? | **No.** It would lose spec 028's measured win (10 m 41 s → 31.7 s, 20.6 GB → 10.4 GB). We add the entrypoint, the `HEALTHCHECK` and the missing `COPY`s inside the current single-stage file |
| 4 | Does `depends_on`/health-gating need work? | **No.** Already correct: `docker-compose.yml:67–71` and `:110–111` |
| 5 | Is `.env` a leaking hazard? | **No** — `.gitignore:2` ignores it and `.env.example` is versioned. The *test* hazard is different (§3.10) |
| 6 | Does the API have `X-API-Key` today? | **No**, and it never had it: `grep X-API-Key app/` → 0 hits. The reference's two-layer story does not transfer |
| 7 | Is `redis.asyncio` available for a readiness probe? | **Yes** — `redis 8.1.0`, `from_url(...)` with `ping`/`aclose` verified under `uv run` |
| 8 | Is there a git remote, i.e. a CI target? | **Yes** — `origin` → `github.com/RoyFlo360/master_ai_engineering_lidr` |

---

## 2. What each track builds, in this repo's terms

### 2.1 Track 0 — Session 14 live parity (your instruction; ships first)

| Reference item | What it becomes here |
| --- | --- |
| `supervisor/competition.py` (238) | `app/domain/graph/supervisor/competition.py` — `conservative_estimator`, `aggressive_estimator`, `compute_divergence` (pure), `synthesizer` returning a **range** |
| `supervisor/sandbox.py` (336) | `app/domain/graph/supervisor/sandbox.py` — `ToolRisk`, `verify_tool_grants`, `ActionRequest`/`GuardDecision`, `guard_action`, `execute_guarded` |
| `agents.py` +140 | `competitive_estimate_generator`, `persistence_agent`, `_apply_divergence_penalty`, `_competition_brief` |
| `build.py` +38/−10 | `build_supervisor_graph(checkpointer=None, *, competitive=False, sandboxed=False)`; local copy of `AGENT_NODES`; `verify_tool_grants()` at build |
| `gate.py` +7 | a **fourth** trigger: `persist_requested` |
| `state.py` +15 | `proposals`, `divergence`, `synthesis`, `persist_requested`, `saved` |
| `config.py` +17 | `SUPERVISOR_COMPETITION_ENABLED`, `SUPERVISOR_DIVERGENCE_PENALTY`, `SUPERVISOR_PERSISTENCE_ENABLED` |
| `schemas.py` +59 | `Stance`, `EstimateProposal`, `SynthesizedEstimate` |
| runner +63 | `--compete`, `--persist`, `_render_competition` |
| king + demos | 3 edge-case transcripts, 3 runnable failure modes + README, 2 traces |

### 2.2 Track A — the pre-work boundary

| # | Artefact | Adaptation |
| --- | --- | --- |
| A1 | `docker-compose.yml` (strict) + `docker-compose.dev.yml` | `api`, `postgres`, `redis` lose `ports:`; `streamlit` keeps `8501`; the dev override restores everything we have today, verbatim |
| A2 | `Dockerfile` + `docker-entrypoint.sh` | copy the **six** client modules missing from the image (`streamlit_app.py` and `streamlit_app_estimation_api.py` are already at `:33`); `RUN_MIGRATIONS`; `alembic upgrade head` leaves the compose `command:`. **No `HEALTHCHECK` in the Dockerfile** — see §2.3 |
| A3 | `app/middleware/service_token.py`, `app/config.py`, `app/main.py`, `tests/conftest.py` | the middleware, `AI_SERVICE_TOKEN`, registration order, and the session-scoped neutralising fixture |
| A4 | client headers (**mandatory**, Q3) | `SERVICE_TOKEN = getenv("AI_SERVICE_TOKEN", "")` — **not** `Settings` (gotcha 7's pattern) — threaded through **both** the injected-`client` and the module-level `httpx` path in each tab |

### 2.3 The UI must still come up — a verified property, not a side effect

Your requirement: `docker compose up` gives you the seven-tab UI on
`localhost:8501`, exactly as today, so you can do manual tests. Three verified facts
constrain how the strict file can be written:

1. **One image serves both services** (`x-estimator-image`, `docker-compose.yml:23–24`).
   `api` and `streamlit` are the same image with different `command:`. A `HEALTHCHECK`
   in the Dockerfile would therefore run **inside the Streamlit container**, probe
   `http://localhost:8000/health` (Streamlit listens on 8501), fail, and mark the UI
   container `unhealthy`. Health probes must be declared **per service in compose**, not
   in the shared Dockerfile.
2. **Streamlit ships its own probe.** Streamlit 1.64.0 registers `/_stcore/health`
   (`streamlit/web/server/starlette/starlette_routes.py`, “Create health check route
   handlers for /_stcore/health”). So the `streamlit` service gets a real healthcheck
   with no new endpoint of ours.
3. **The tabs write run bundles under `exercises/*/runs/`,** resolved from
   `Path(__file__).resolve().parent` (`streamlit_graph_tab.py:22–24`,
   `streamlit_live_graph_tab.py:24–30`, `streamlit_supervisor_tab.py:22`). Those dirs
   are created with `mkdir(parents=True, exist_ok=True)`
   (`streamlit_live_graph_tab.py:744`, `streamlit_supervisor_tab.py:398`), so a
   self-contained image needs `exercises/` writable — which means the UI service keeps
   a bind mount (or a named volume) for it. The API does not need any bind mount.

What that means, concretely:

| Service | `ports:` in the strict file | `env_file` | Healthcheck | Bind mount |
| --- | --- | --- | --- | --- |
| `streamlit` | **yes**, `8501` | **`.env`** (added in A0) | `/_stcore/health` | `exercises/` only |
| `api` | **no** | `.env` | `/health` via `python -c urllib` | none |
| `postgres` | no | — | `pg_isready` (exists) | named volume (exists) |
| `redis` | no | — | `redis-cli ping` (exists) | none |

The `api` healthcheck in compose is also what makes `depends_on` honest: today
`streamlit` waits on `api` with the short `depends_on` form
(`docker-compose.yml:110–111`), which only waits for the container to *start*, not for
uvicorn to answer. A0 upgrades it to `condition: service_healthy` — the same fix the
exercise asks for, applied to the one edge that actually matters for the UI.

### 2.4 Track B — the live session

| # | Artefact | Adaptation |
| --- | --- | --- |
| B1 | `app/routers/health.py` | `GET /health/ready` → 200/503 with `checks.{vector_db,redis}.{ok,detail}`, 2.0 s per-check timeout, **no LLM**; added to the exempt set |
| B2 | `.github/workflows/ci.yml` | `changes` → `lint-test` (a `pgvector` service container) → `contract`. No registry, no deploy (Q5) |
| B3 | `scripts/check_contract.py` + `docs/contract/streamlit-consumed-routes.json` | the manifest is built from **our** clients: 13 route constructions across 8 modules |
| B4 | `scripts/smoke_test.py` | stdlib only, post-deploy, against a real stack; five checks free, the end-to-end one behind `--with-estimate` (Q8) |
| B5 | `exercises/session-15/failure_modes/` + `tests/test_failure_modes_s15.py` | five fixtures + the both-halves guard (broken file still broken, real file still correct) |
| B6 | `docs/deployment.md`, `docs/runbooks/ai-service-down.md` | ours, not the reference's EC2 walkthrough |

---

## 3. Conflicts found reading the reference against this repo

### 3.1 The reference has two auth layers; we have zero — do not fabricate the inner one

The reference's `service_token.py` is the **outer** layer over S9's per-router
`X-API-Key`. Ours never built S9 auth; `AGENTS.md` lists "no auth" as a property of
this project. So the token becomes the only layer and
`test_the_two_auth_layers_are_independent` has no meaning here. The docs must say
"first and only layer", never imply parity with a layer we do not have.

### 3.2 The token's blast radius is the whole UI, not one backend

In the reference, exactly one process (Rails) calls the AI service, so "the backend
sends the token" is one code path. Here **eight modules** construct the thirteen route
URLs, and the call sites are split in two:

- an injected `client` when one is passed (test seam), and
- a module-level `httpx.get/post` fallback otherwise —
  `streamlit_graph_tab.py:186,191`, `streamlit_live_graph_tab.py:471,475,481`,
  `streamlit_rag_tab.py:189,195`, `streamlit_supervisor_tab.py:210,216,218`.

Adding a header to only one branch leaves the other broken in a way no test will see.
That is a plan constraint, not an implementation detail.

### 3.3 Two of the reference's five symptoms do not apply

It fixes (a) a compose that was only an `include:` of two subproject files, (b) a
compose project created per subfolder, (c) images without the code inside, (d) a
published AI port, (e) an unauthenticated surface plus an un-ignored root `.env`.
We have (c), (d) and (e, partly). We have **no** `include:` and **no** subproject
compose. Do not introduce them to match the narrative.

### 3.4 Our image is a single stage on purpose

`Dockerfile:6` is `python:3.14-slim` with
`--mount=type=cache,target=/root/.cache/uv` (`:29–30`). The reference is multi-stage
`python:3.11` with `--no-dev`. Converging loses the measured build win **and** breaks
`docker compose exec api pytest -q` (`README.md:76`), because `--no-dev` drops
`pytest`. Keep the single stage; add the entrypoint.

### 3.5 Migrations in `command:` is load-bearing for one workflow

`docker-compose.yml:48–50` runs `alembic upgrade head && uvicorn … --reload`. Moving
migrations to the entrypoint is right, but the `--reload --reload-dir app` flag must
survive **in the dev override**, not in the strict file — otherwise every Python edit
stops reloading.

### 3.6 Non-root is a trap in this specific image

`UV_PROJECT_ENVIRONMENT=/opt/venv` (`Dockerfile:10`) and
`HF_HOME=/root/.cache/huggingface` (`docker-compose.yml:59`) are root paths. A `USER`
line without moving both makes the reranker fail lazily, at the first retrieval, not
at boot. The exercise's "done" list does not require non-root; treat it as optional.

### 3.7 The live branch's 500 → 503 remaps are a contract change

`session_15_live` changes `embeddings.py` (×2), `estimate_stages.py` (`RetrievalError`
→ 503), and four sibling routers. Ours publishes specific codes in `AGENTS.md` and
tests pin them: `app/embedding_pipeline/router.py:61,123` → 500,
`app/generation/rag/retrieval/router.py:121,151` → 500. Adopting this silently
rewrites a documented contract, so it is **Q7**, not a free port.

### 3.8 `app.openapi()` counts appear in prose, not in a test

`docs/architecture.md:86` says "Forty paths … forty-one operations" and nothing
asserts it. Adding `/health/ready` makes it 41/42 and a docs sweep must follow.
Writing the assertion now is a two-line test that prevents the next drift — worth
doing in B1, not as a separate phase.

### 3.9 The `.env` on disk turns the suite red the moment the token lands

`app/config.py:10` pins `ENV_FILE = <repo>/.env` and `:30` sets `env_file=ENV_FILE`.
That file **exists in this checkout** (keys: `LLM_PROVIDER`, `LLM_MODEL`,
`DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `APP_ENV`, `LOG_LEVEL`,
`METADATA_*`); there is no `AI_SERVICE_TOKEN` in it yet. Eight test modules build
`TestClient(app)` and enter the real lifespan
(`test_corpus_index_api.py:84,142`, `test_estimations_api.py:26`,
`test_estimation_v1.py:122`, `test_evals_run.py:81`, `test_ingestion_api.py:184`,
`test_sessions_acb.py:88`, `test_stress_runner.py:79`). Add the token to that file
before the fixture exists and all of them 401 — green today, red tomorrow, green in
CI. The fixture must be **session-scoped** and call `get_settings.cache_clear()`,
because `tests/conftest.py:31–32` only patches two modules and `get_settings` is
`lru_cache`d (`app/config.py:287–290`).

### 3.10 `docs` claim `runs/` is gitignored; no rule exists

`AGENTS.md` lists `runs/ (gitignored)` for the session-13 and session-14 kits, and
`.gitignore` has **no** `exercises/*/runs/` line (verified). Anything this plan
writes under `exercises/session-15/runs/` would show up untracked. One line fixes it;
it belongs in A0's closeout.

### 3.11 Q3's mechanics — `.env` as the token's single source, with two hard gates

You asked whether the token can come from `.env`. **Yes**, and that is the better
shape than a second knob — but two verified facts constrain it:

1. **`Settings` has `extra="forbid"`.** Verified by building `Settings(_env_file=…)`
   against a file containing `AI_SERVICE_TOKEN=abc123`:
   `ValidationError: ai_service_token — Extra inputs are not permitted
   [type=extra_forbidden]`. So the token may enter `.env` **only after** the field
   exists in `app/config.py`. Ordering is not advisory: phase 0.0 (config fields) and
   A2 (the field + the middleware) must land **before** anyone adds the key to `.env`.
2. **The `streamlit` service has no `env_file`.** `docker-compose.yml:94–111` sets
   only `ESTIMATOR_API_BASE_URL` and the four `STREAMLIT_*` vars; `env_file: .env`
   exists on `api` alone (`:60–61`). Today the loader's `load_dotenv()` (`:44`) papers
   over this because the bind mount puts `.env` at `/srv/app`. **Under the strict
   compose (A0) and a self-contained image (A1) there is no bind mount**, so the
   token would reach the API but not the UI. A0 must add `env_file: .env` to
   `streamlit`.

One name, two readers: `AI_SERVICE_TOKEN` is a `Settings` field for the API
middleware **and** a `getenv()` read in the clients (gotcha 7's pattern — the
Streamlit apps are not `Settings` consumers). One key in `.env` serves both sides.
The loader imports the tab modules at `:358+`, well after `load_dotenv()` at `:44`, so
a module-level `getenv` in a tab resolves the same value.

**Consequence:** Q3 is option **B**, not A — the token is on whenever `.env` carries
one, and A3 (headers in all eight client modules) becomes mandatory in the same
change. `.env.example` ships it **blank**, so a fresh clone runs with the guard off
and the suite green.

---

## 4. Decisions

### 4.1 Settled (do not re-open)

| # | Decision | Answer |
| --- | --- | --- |
| S1 | The unit of the session | Deployment. No new AI behaviour; Track 0 is the one exception and it is yours |
| S2 | Where migrations run | The entrypoint, with `RUN_MIGRATIONS=false` as the escape hatch |
| S3 | Where the token lives | `app/middleware/service_token.py`, registered as an HTTP middleware |
| S4 | What a blank token does | Disables the guard |
| S5 | Which services publish | `streamlit` only, in the strict file |
| S6 | Image structure | Single stage, spec 028's cache mount kept |
| S7 | Non-root | Skipped (not in the DoD; §3.6) |
| S8 | The spec number | **031** — `specs/` ends at `030` and `docs/decisions.md` has 30 rows |
| S9 | CI provider | GitHub Actions, `ubuntu-latest`, `astral-sh/setup-uv@v5` |
| S10 | Test posture | Hermetic always; the one end-to-end estimation is opt-in (`--with-estimate`) and never runs in the suite or CI |

### 4.2 Answered 2026-12-13

| # | Question | Answer | Effect on this plan |
| --- | --- | --- | --- |
| Q1 | Track 0 scope | **Full parity**; the sandbox is implemented **inside spec 031**, not deferred to a later spec | Group 0 ships as-is: 0.0–0.4 all in one spec and one commit |
| Q2 | Compose shape | **A** — strict root file + dev override | A0 unchanged |
| Q3 | Token source | **From the `.env` file** — one key, `AI_SERVICE_TOKEN`; `.env.example` ships it **blank**, the real value goes in `.env` when you run the manual Docker tests after implementation | Becomes option **B** (§3.11): A3 (client headers) is **mandatory**, not conditional, and A0 adds `env_file: .env` to `streamlit` |
| Q4 | Image contents | **A** — keep dev deps in the image | A1 unchanged; `docker compose exec api pytest -q` keeps working |
| Q5 | CI scope | **A** — lint + tests + contract, no registry | B2 unchanged; `ruff` joins the `dev` group |
| Q6 | EC2 / Caddy / TLS / systemd | **Out of scope** | §11 non-goals; no `deploy/`, no `docker-compose.prod.yml` |
| Q7 | The 500 → 503 remaps | **Defer** — `session_15_live` is not in scope now | B1 adds `/health/ready` **without** touching any existing status code |
| Q8 | The proof trace | **Five checks + one end-to-end**, the end-to-end **behind a flag** for the tests | B4's smoke script gains `--with-estimate`, off by default; the trace records five checks free and check 4b only when the flag is passed |
| Q9 | The brief | **`MISSING-session15.md` is the brief.** No `instructions_session15.md` exists and none is needed | Spec 031 cites `MISSING-session15.md` §0 as its source, not a reconstruction |

---

## 5. Phases

Each phase ends with `uv run pytest -q` and
`uv run pytest -q tests/test_docs_links.py` green. TDD ordering is §6: red tests first.

### Group 0 — Session 14 live parity

**0.0 — Spec, config, decision record (0.25 day).**
- `specs/031-session-15-deployment.md` (scope: Track 0 + A + B, with D1's reversal
  stated). `docs/decisions.md` gains the 031 row (the docs-link test enforces it).
- Three `SUPERVISOR_*` fields after `app/config.py:236`; `.env.example` the same.
- **Verify:** `tests/test_docs_links.py`; `tests/test_config.py`.

**0.1 — Sandbox first (1 day).**
- `sandbox.py`: `ToolRisk`, `GrantVerificationError`, `verify_tool_grants`,
  `ActionRequest`, `GuardDecision`, `_redact`, `_human_approved`, `guard_action`
  (privilege + arguments + tenancy `estimation_id`), `_default_sink`,
  `execute_guarded`. Builds on the existing `privilege.py` (`:42`, `:131`) — no
  re-implementation.
- **Verify:** `tests/test_supervisor_sandbox.py` — a write is denied without a human
  `approve`; an `estimation_id` mismatch is denied; the sink is side-effect free; a
  read never needs approval.

**0.2 — State, gate, build (0.5 day).**
- Five `state.py` fields; the fourth gate trigger; `build_supervisor_graph(..., *,
  competitive, sandboxed)` with `verify_tool_grants()` and `persistence_agent` after
  the gate only when `sandboxed`.
- **Verify:** the default build's `draw_mermaid()` is byte-identical to today's
  (that is the "off by default" claim); `sandboxed=True` adds exactly one node and
  one leg; `review_reasons` has four triggers.

**0.3 — Competition (1 day).**
- `competition.py` + `competitive_estimate_generator` + `_apply_divergence_penalty`
  + `EstimateProposal`/`SynthesizedEstimate`/`Stance`.
- **Verify:** `compute_divergence` is pure and total (0, 1, 2 proposals); the
  synthesizer returns a **range** whose `low ≤ high`; the penalty never pushes
  confidence below 0 or above 1.

**0.4 — Runner, kit, docs (0.75 day).**
- `--compete`, `--persist`, `_render_competition`; three edge cases; three
  failure-mode demos + README; `tests/test_failure_modes_s14.py` asserting both halves;
  AGENTS.md + `docs/decisions.md` + `specs/README.md`.
- **Verify:** `uv run python scripts/run_supervisor_s14.py --help` lists both flags;
  the three demos import and exhibit their defect (`--scripted` where it applies).

### Group A — the boundary

**A0 — Compose split (0.5 day).**
- Strict file: remove `api` (`:65–66`), `postgres` (`:83–84`) and `redis`
  (`:33–35`) host ports. Dev override restores all three plus `.:/srv/app`
  (`:63`, `:107`), `--reload` (`:50`) and the two polling variables (`:56`, `:105`).
- **Keep `streamlit` on `8501` and make it healthy** (§2.3): `env_file: - .env`
  (it has none today, `:94–111`), a healthcheck on `/_stcore/health`, and a bind mount
  for `exercises/` only (the tabs write run bundles under it).
- **Give `api` a compose healthcheck** (`python -c urllib` against `/health`) and
  upgrade `streamlit`'s `depends_on` from the short form (`:110–111`) to
  `condition: service_healthy`. The short form waits for *start*, not for uvicorn.
- **No `HEALTHCHECK` in the Dockerfile.** One image serves both services, so a
  Dockerfile healthcheck would probe port 8000 inside the Streamlit container and mark
  the UI unhealthy (§2.3). Probes are per service.
- `.gitignore`: `exercises/*/runs/` (§3.10).
- Rewrite `README.md:64–111`, `docs/operations.md:46–134`,
  `docs/architecture.md:15–43` in the same change.
- **Verify:** `docker compose config -q` and the two-file form both exit 0;
  `curl.exe --max-time 3 http://localhost:8000/health` **fails** on the strict file;
  `curl.exe -s -o NUL -w "%{http_code}" http://localhost:8501` → 200;
  `docker compose ps` shows `streamlit` and `api` **healthy**, not `running`;
  `docker compose config` shows `env_file` under `streamlit`.

**A1 — Dockerfile and entrypoint (0.75 day).**
- `COPY streamlit_*.py ./` — **six** modules are missing today
  (`streamlit_app_loader.py`, `streamlit_graph_tab.py`,
  `streamlit_live_graph_tab.py`, `streamlit_agent_tab.py`,
  `streamlit_rag_tab.py`, `streamlit_supervisor_tab.py`); `streamlit_app.py` and
  `streamlit_app_estimation_api.py` are already at `Dockerfile:33`.
- `docker-entrypoint.sh`; `ENTRYPOINT`; `alembic upgrade head` out of the compose
  `command:`. **No `HEALTHCHECK`** — it belongs in compose (§2.3).
- **Verify:** `docker build`; `docker run --rm <tag> alembic current` prints a
  revision with **no** bind mount; `docker run --rm -e RUN_MIGRATIONS=false <tag>
  alembic current` skips; `docker run --rm <tag> streamlit --version` succeeds (which
  it cannot today, because the loader is absent from the image); the app-only rebuild
  is still ~8 s (`docs/operations.md:104–105`).

**A2 — Service token (1.5 days, test-first).**
- `app/middleware/service_token.py`: `SERVICE_TOKEN_HEADER`, `EXEMPT_PATHS`,
  `_is_exempt`, the middleware, the 401 body, the `service_token_rejected` event,
  `compare_digest`, `OPTIONS` bypass.
- `app/config.py`: `AI_SERVICE_TOKEN: str | None = None` after `:236`; `.env.example`.
- `app/main.py`: `app.middleware("http")(…)` **after** `add_middleware(CORSMiddleware)`
  (`:127–133`) and **before** `include_router` (`:135–148`).
- `tests/conftest.py`: a session-scoped autouse fixture that pops the token from
  `os.environ`, pins `get_settings().AI_SERVICE_TOKEN = None`, and clears the cache
  on both edges (§3.9).
- **Verify:** `tests/test_service_token.py` — 8 cases: health open, docs open, no
  token → 401, wrong token → 401, a previously-unprotected route now covered, valid
  token passes, blank disables, 401 body shape. Then the whole suite **with** a token
  temporarily in `.env` — it must stay green, which is the fixture's only job.

**A3 — Client headers (0.75 day, mandatory per Q3).**
- `SERVICE_TOKEN = getenv("AI_SERVICE_TOKEN", "")` read once per module
  (gotcha 7's pattern; **not** `Settings`), building a headers dict that is empty
  when the token is blank so local runs stay unauthenticated.
- Apply it to **both** branches of every call site (§3.2): the injected `client`
  path and the module-level `httpx` path — 10 call sites across
  `streamlit_graph_tab.py:186,191`, `streamlit_live_graph_tab.py:471,475,481`,
  `streamlit_rag_tab.py:189,195`, `streamlit_supervisor_tab.py:210,216,218` — plus
  the loader's `get`/`post` at `streamlit_app_loader.py:84,96,103` and the two
  single-endpoint clients (`streamlit_app.py:11`,
  `streamlit_app_estimation_api.py:7`). Sending a header the server ignores when the
  token is blank is harmless; adding it only where a client is injected is not.
- **Verify:** one test per module asserting the header dict is built from the env;
  one test per module monkeypatching `httpx.post` to assert the module-level path
  carries it; one test asserting an empty token produces no header (so the suite and
  a fresh clone stay unauthenticated).

### Group B — the live session

**B1 — Readiness probe (0.5 day).**
- `app/routers/health.py`: `PROBE_TIMEOUT_SECONDS = 2.0`, `_check_vector_db` via
  `get_async_session_factory` (`app/persistence/database.py:193`),
  `_check_redis` via `redis.asyncio` + `REDIS_URL` (`app/config.py:50`),
  `GET /health/ready`, added to `EXEMPT_PATHS`. Plus the OpenAPI-count assertion (§3.8).
- **Verify:** 200 with both fakes answering; 503 naming the broken dependency;
  200/503 without a token when one is set; `app.openapi()` → 41/42.

**B2 — CI (1 day).**
- `ruff` into `[dependency-groups] dev` (Q5). `ci.yml`: `changes` (paths-filter) →
  `lint-test` with a `pgvector` **service container** and a throwaway `DATABASE_URL`
  → `contract`. `python install 3.14` to match `requires-python`.
- **Verify:** `uv run ruff check .` exits 0; the YAML parses
  (`uv run python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"`);
  a local `uv run pytest -q` with the CI's env vars reproduces the run.

**B3 — Contract (0.5 day).**
- `scripts/check_contract.py` (imports the app, reads `app.openapi()`, no server) +
  `docs/contract/streamlit-consumed-routes.json` (13 routes, 8 modules) +
  `tests/test_contract.py` (manifest non-empty, every route resolves, both probes need
  no token).
- **Verify:** exit 0 on the real manifest; renaming one path in a copy makes it exit
  1 and name client/method/path.

**B4 — Smoke script + failure modes (1 day).**
- `scripts/smoke_test.py` (stdlib, `--base-url`, `--ai-url`): the **five checks** by
  default, and check 4b — one end-to-end estimation — only behind **`--with-estimate`**
  (Q8). The flag is off by default so the hermetic suite and CI never reach a
  provider; `tests/test_smoke_test.py` exercises the parser and the skip path, never
  the billed branch.
- `exercises/session-15/failure_modes/` (5 fixtures + README);
  `tests/test_failure_modes_s15.py` (both halves).
- **Verify:** `uv run pytest -q tests/test_failure_modes_s15.py tests/test_smoke_test.py`;
  the smoke script exits 1 against nothing listening and 0 against a dev stack; with
  no flag it makes zero LLM calls (asserted by the test, not by inspection).

**B5 — Docs, runbook, closeout (0.75 day).**
- `docs/deployment.md` (start-up + the five checks, in our words),
  `docs/runbooks/ai-service-down.md` (symptom → layer → fix), AGENTS.md (Layout,
  Endpoints, gotchas: the middleware order, the fixture, the ports),
  `docs/data-flows.md` (flow 18: the compose boundary), `specs/README.md`,
  `docs/decisions.md`.
- **Verify:** the full suite; docs links; `uv lock --check`; a `git diff --stat`
  that touches no `app/generation/` file.

**Estimate:** Track 0 ≈ 3.25–3.5 days · Track A ≈ 3.0–3.5 days · Track B ≈ 4.0–4.25
days = **10.5–11.5 working days**, plus 0.25 for the spec. One billed operation, only
when you run check 4b yourself with `--with-estimate`.

---

## 6. TDD protocol and test strategy

The operating model is the one the last four sessions used: red first, disjoint
ownership, the backend never weakens a test.

### 6.1 The protocol

1. **Red first, per phase** — the failure must be an assertion, not an `ImportError`.
2. **Backend may not weaken, skip or rewrite a QA test.** A wrong contract escalates.
3. **One behavioural assertion per test**, except where a sequence *is* the contract
   (the middleware order, the entrypoint's `exec`).
4. **Hermetic always** — no network, no `.env`, no Redis, no Postgres in `tests/`.
5. **Async tests use `asyncio.run`** — no `pytest-asyncio` in this repo.
6. **Only the runner writes into `exercises/`.** No test writes to a committed folder.
7. **No test may depend on a host port.** That is the whole point of A0.

### 6.2 Owner map

| Owner | Files |
| --- | --- |
| QA-0 | `tests/test_supervisor_sandbox.py`, `tests/test_supervisor_competition.py`, `tests/test_failure_modes_s14.py` |
| QA-A | `tests/test_service_token.py`, `tests/test_conftest_isolation.py` |
| QA-A2 | `tests/test_streamlit_token_headers.py` — **mandatory** per Q3 |
| QA-B | `tests/test_health_ready.py`, `tests/test_contract.py`, `tests/test_failure_modes_s15.py`, `tests/test_openapi_surface.py`, `tests/test_smoke_test.py` |
| BE-0 | `app/domain/graph/supervisor/{sandbox,competition}.py`, the `agents/build/gate/state` edits, `app/domain/graph/schemas.py` |
| BE-A | `app/middleware/service_token.py`, `app/config.py`, `app/main.py`, `tests/conftest.py`, `docker-compose*.yml`, `Dockerfile`, `docker-entrypoint.sh` |
| BE-B | `app/routers/health.py`, `scripts/check_contract.py`, `scripts/smoke_test.py`, `.github/workflows/ci.yml` |
| Architect | `specs/031`, `pyproject.toml`, `.env.example`, `.gitignore`, `docs/*`, `AGENTS.md`, `README.md`, closeout |

### 6.3 The categories

| Category | Files | Proves |
| --- | --- | --- |
| **Unit** | `test_supervisor_sandbox.py`, `test_supervisor_competition.py` | the grant table, the divergence arithmetic, the sink's purity |
| **Decision table** | `test_service_token.py` (path × header × configured), `test_health_ready.py` (dependency × state) | both rule sets are total and ordered |
| **Integration** | `test_contract.py`, `test_failure_modes_s15.py` | OpenAPI vs manifest, the fixtures vs the real files |
| **Security** | `test_service_token.py` | no value in a log line, no `==`, `OPTIONS` never 401s |
| **Config shape** | `test_openapi_surface.py` | 41/42, so prose cannot drift again (§3.8) |
| **Isolation** | `test_conftest_isolation.py` | a `.env` carrying `AI_SERVICE_TOKEN` cannot 401 the suite (§3.9) |
| **Maintainability** | `test_failure_modes_s15.py` | the strict compose keeps `service_healthy` and publishes only `streamlit` |

### 6.4 The three regressions to port first

- `test_health_stays_open_so_the_healthcheck_works` — if `/health` falls behind the
  token, the container never becomes healthy and compose blocks in cascade. The
  failure is bewildering: the app works, compose will not start it.
- `test_the_guard_covers_endpoints_that_had_no_auth_before` — the point of middleware
  over `Depends`. Name three of ours explicitly (`/api/v1/usage`,
  `/embeddings/index/stats`, `PUT /api/v1/config/retrieval`).
- `test_analyse_the_strict_compose_publishes_only_the_ui` — the failure-mode guard's
  both-halves shape applied to our own compose, so A0 cannot silently regress.

---

## 7. Deliberate differences — do not converge

| # | Ours | Reference | Why |
| --- | --- | --- | --- |
| 1 | One image for `api` + `streamlit` (spec 028) | two images | Two `build:` entries built the Dockerfile twice: 20.6 GB × 2 |
| 2 | Single stage, uv cache mount | multi-stage, `--no-dev` | Measured: 10 m 41 s → 31.7 s, 20.6 GB → 10.4 GB |
| 3 | 4 services, one pgvector | 5 services, `postgres` + `vector-db` | One database by design (spec 012) |
| 4 | No `X-API-Key` layer | outer token + inner per-router key | We never built S9 auth; do not invent a two-layer test |
| 5 | Prompts are Jinja files | prompt constants in modules | Repo rule: never f-string a prompt |
| 6 | `streamlit` is the published entry point | Rails is | Our UI *is* the human entry point; the API is what must hide |
| 7 | No EC2/Caddy | full prod stack | Q6 |
| 8 | The env key is `AI_SERVICE_TOKEN`, read by `Settings` on the server and by `getenv` in the clients | the same name read through `Settings` on both sides | Gotcha 7: the Streamlit apps read env directly and are not `Settings` consumers. One key, two readers |
| 9 | 500s stay where `AGENTS.md` says | several 500 → 503 | Q7 |
| 10 | Track 0 ships although the S14 brief excludes it | it is in `session_15` | Your instruction; recorded as D1 in `MISSING-session15.md` |

---

## 8. The exercise's "done" → evidence in this repo

| Requirement | Proven by | Artefact |
| --- | --- | --- |
| `docker compose up` brings everything up | A0 + a manual run | `tests/test_failure_modes_s15.py`, the trace |
| `docker compose ps` shows healthy | the per-service healthchecks (§2.3) | the trace |
| The UI serves on its host port | A0 — `curl http://localhost:8501` → 200 | the trace |
| The API does **not** answer from the host | A0 | the trace (`curl` fails) |
| The API answers inside the network | A1 + A2 | the trace |
| Without the token everything is 401 except the probes | A2 | `tests/test_service_token.py` |
| An end-to-end estimation works in containers | Q8 — `scripts/smoke_test.py --with-estimate` | the trace's check 4b (only when the flag is passed) |
| `down && up` keeps the data | named volumes | the trace with a row count |
| `.env.example` versioned, `.env` ignored | already true | `.gitignore:2` |
| A deployment doc with the five checks | B5 | `docs/deployment.md` |

Track 0's own DoD: the supervisor graph built with `competitive=True` and
`sandboxed=True` still passes the 90 existing supervisor tests, and the three
failure-mode demos reproduce their defects.

---

## 9. The artifact contracts

### 9.1 `exercises/session-15/`

```
exercises/session-15/
  README.md                        the exercise in our words + how to run
  example_run_compose.txt          the five checks, captured from THIS stack
  failure_modes/                   five minimal defects + README
    01-image-does-not-build.Dockerfile
    02-wrong-boot-order.yml
    03-localhost-vs-service-name.yml
    04-ports-leak.yml
    05-token-mismatch.env
  runs/                            optional bundle (gitignored — the rule lands in A0)
```

Rules:

- **Written here, not copied.** The reference's trace elides its retrieval call
  (`curl ... /v1/retrieval/search` then "chunks recuperados: 3") and reports
  `budget_chunks = 1609`, `documents = 89` from its own corpus. None of those numbers
  appear in ours; every line is captured from this stack.
- **No secrets in the trace.** The token is shown as `[redacted]`, never its value.
- **The five checks are the acceptance test**, not a narrative.
- **Check 4b is optional and marked as such.** The committed trace shows
  `$ python scripts/smoke_test.py --base-url http://localhost:8501 --ai-url
  http://ai-service:8000` (five checks), and, only if you ran it, a second block
  headed `4b — end-to-end estimation (--with-estimate)` with the payload, the
  `estimation_id`, the elapsed time and the billed token usage. A trace without 4b
  is complete, not truncated.

### 9.2 `exercises/session-14/` (extended by Track 0)

Add `edge_cases/{low_confidence,no_precedent,out_of_historical_range}.txt`,
`failure_modes/{interrupt_no_resume,routing_no_converge,state_clobber}.py` + README,
and `example_run_competition.txt` / `example_run_persistence.txt` (structural
captures; billed runs only if you authorize them separately).

### 9.3 The commands

```powershell
# A0 — the strict stack, then the five checks
docker compose config -q
docker compose up -d --build
docker compose ps
curl.exe --max-time 3 http://localhost:8000/health          # MUST fail
docker compose exec streamlit python -c "import urllib.request; print(urllib.request.urlopen('http://api:8000/health').read())"

# A0 — the dev override restores what we have today
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# A1 — self-contained image, no bind mount
docker build -t estimator:s15 .
docker run --rm estimator:s15 alembic current
docker run --rm -e RUN_MIGRATIONS=false estimator:s15 alembic current

# A2 — the token
docker compose exec api python -c "import urllib.request as u; u.urlopen('http://localhost:8000/api/v1/usage').read()"   # 401 when set

# B1/B3 — probe and contract
uv run python scripts/check_contract.py
uv run pytest -q tests/test_health_ready.py

# B4 — the five checks (free), then optionally the end-to-end one
docker compose exec streamlit python scripts/smoke_test.py --base-url http://localhost:8501 --ai-url http://api:8000
docker compose exec streamlit python scripts/smoke_test.py --base-url http://localhost:8501 --ai-url http://api:8000 --with-estimate   # billed, opt-in

# Everything
uv run pytest -q
uv run pytest -q tests/test_docs_links.py
uv run ruff check .
```

---

## 10. Risks

1. **The brief does not exist.** Every "done" bullet above is reconstructed. If the
   real one asks for a different boundary (nginx, a `Makefile`, a different port),
   A0/A1 change. This is risk #1 because it is the only one that can invalidate the
   whole shape.
2. **Track 0 contradicts the S14 brief.** `instructions_session14.md:77–79` excludes
   competition and sandboxing, and `MISSING-session14.md:613` recorded them as out of
   scope on that basis. Shipping them now is a deliberate reversal, and both documents
   still say otherwise. `specs/031` must state the reversal, or a reader of
   `MISSING-session14.md` will conclude the plan is wrong.
3. **The token fixture is the whole session's hinge.** Without it, the first person to
   put a token in `.env` reddens 8 test modules at once with a symptom (401 everywhere)
   that points at the app, not at the fixture.
4. **Two HTTP paths per client module.** §3.2. A header added to the injected branch
   only passes every test and breaks the real UI.
5. **A0 breaks documented workflows by design.** `README.md:82` ("API on
   localhost:8000"), `AGENTS.md`'s `uv run uvicorn` block and every `curl
   localhost:8000` in `docs/operations.md:46–134`. All three must move to the dev
   override in the same change.
6. **CI cost is unmeasured.** `uv sync` pulls torch/CUDA (~6.8 GB per
   `docs/operations.md:120–125`). A `pgvector` service container plus that sync is not
   a two-minute job; the reference's path filter exists for exactly this reason.
7. **`ruff` is not a dependency today.** Adding it changes `uv.lock`, so the first CI
   run and the local `uv sync` must be reconciled in one change.
8. **The `HEALTHCHECK` probes liveness, not readiness.** A container that is "healthy"
   but cannot reach Postgres would be routed traffic. B1's `/health/ready` is what
   fixes that; do not conflate them in the docs, or the Docker healthcheck gets blamed
   for a database outage.
9. **Track 0 grows the mutation surface.** `compute_divergence` and `guard_action` are
   exactly the kind of pure decision logic `[tool.mutmut]` exists for. Decide whether
   they join the scope or not; the gate is already open at 59.6% on Session 13's
   targets (spec 029).
10. **`docker compose down -v` destroys the corpus.** The trace must use `down`, never
    `down -v`, and `docs/deployment.md` must say so next to the command.

---

## 11. Non-goals

- `estimator-web/` — ignored everywhere.
- `business-backend/` (Rails) — no Rails layer here; its `BaseClient` token merge and
  its 685-file rename have no counterpart.
- `origin/session_16[_live]`, `origin/session_17_live` — later sessions; their eval-in-CI
  hooks appear only as a commented block and are implemented nowhere.
- EC2, Caddy, TLS, GHCR publishing, `dependabot.yml` (Q5, Q6).
- Splitting `postgres` into two services.
- Renaming `app/` to a subdirectory to mirror `ai-service/`.
- Any change to retrieval, generation, the graphs' routing logic, or the supervisor's
  existing five settings (Track 0 adds three, changes none).
- The 500 → 503 remaps (Q7).
- A new database table, migration or Redis store.
- Re-recording any existing trace under `exercises/session-13/` or `-14/`.

---

## Appendix A — reference inventory

| Freeze | Delta | What it gives |
| --- | --- | --- |
| `session_14_live` @ `c5ab08b` | 24 files, +2023 / −10 | `competition.py` 238, `sandbox.py` 336, `agents.py` +140, `build.py` +38, `gate.py` +7, `state.py` +15, `config.py` +17, `schemas.py` +59, runner +63, 4 failure-mode files, 3 edge cases, 2 traces, 5 test files |
| `session_15` @ `8c69b72` | 8 files +694 / −49 outside the rename | `docker-compose.yml` 202, `docker-compose.dev.yml` 69, `.env.example` 101, `Dockerfile` 87, `docker-entrypoint.sh` 26, `service_token.py` 115, `test_service_token.py` 122, `conftest.py` 186, `deployment-local.md` 270, kit 188 + 106 |
| `session_15_live` @ `50e9aad` | 47 files, +4206 / −25 excluding Rails | `ci.yml` 472, `health.py` 113, `check_contract.py` 109, contract json 56 (30 routes, 7 clients), `smoke_test.py` 421, `docker-compose.prod.yml` 181, `deploy/` 3 files (245), 4 docs (1079), 5 failure modes, 3 test files (416) |

**Reference test files (S15):** `test_service_token.py` 122 (8 tests),
`test_health_ready.py` 90 (4), `test_contract_v1.py` 156 (8),
`test_failure_modes_s15.py` 170 (11).

## Appendix B — the edits outside the new modules

- `app/config.py`: `AI_SERVICE_TOKEN` after `:236` (A2); the three `SUPERVISOR_*` live
  fields there too (0.0).
- `.env.example`: the token + the three supervisor keys.
- `app/main.py`: one `app.middleware("http")(…)` after `:133`; one router include for
  health after `:148`.
- `.gitignore`: `exercises/*/runs/` (A0).
- `.dockerignore`: no change — it already excludes everything not `COPY`ed, and A1's
  new `COPY`s are of files it does not exclude.
- `docker-compose.yml` + `docker-compose.dev.yml`: the split.
- `Dockerfile`: six `COPY`s (the missing client modules), `ENTRYPOINT`, `HEALTHCHECK`.
- `pyproject.toml`: `ruff` in `dev` (Q5); `[tool.mutmut]` scope if Track 0 joins it.
- `streamlit_*.py`: the `AI_SERVICE_TOKEN` → header plumbing, **mandatory** (Q3).
- Docs: `AGENTS.md`, `README.md`, `docs/{architecture,data-flows,operations,decisions}.md`,
  `specs/README.md`, plus the two new documents.
- New: `specs/031-session-15-deployment.md`, `app/middleware/service_token.py`,
  `app/routers/health.py`, `docker-entrypoint.sh`, `docker-compose.dev.yml`,
  `scripts/{check_contract,smoke_test}.py`, `docs/contract/…json`,
  `exercises/session-15/**`, `.github/workflows/ci.yml`.

---

## 12. What I need from you before writing code

**Nothing. All questions answered — the plan is approved.**

| # | Answer |
| --- | --- |
| Q1 | Full parity; the sandbox is implemented inside spec 031 |
| Q2 | Strict root compose + dev override |
| Q3 | One key, `AI_SERVICE_TOKEN`, read from `.env`; `.env.example` ships it **blank** |
| Q4 | Keep the dev group in the image |
| Q5 | Lint + tests + contract in CI; no registry |
| Q6 | EC2 / Caddy / TLS out of scope |
| Q7 | The 500 → 503 remaps deferred |
| Q8 | Five checks + one end-to-end behind `--with-estimate` |
| Q9 | `MISSING-session15.md` **is** the brief |
| — | `docker compose up` must still serve the UI on `localhost:8501` (§2.3) |

**One consequence you should know before the token lands.** `.env.example` carries
`AI_SERVICE_TOKEN=` (blank), so a fresh clone runs with the guard off and the suite
green. When you want to exercise the boundary by hand, put a real value in `.env`
(`openssl rand -hex 32`) *after* phase A2 has added the field — `Settings` has
`extra="forbid"`, so a token in `.env` before the field exists raises
`ValidationError` and every `uv` command fails at import. A2 adds the field; you add
the value. Nothing else changes.

**Start:** phase **0.0** — `specs/031` (Track 0 + A + B in one spec, with the S14-live
reversal stated), the `docs/decisions.md` row, and the three `SUPERVISOR_*` fields —
then the red tests for **0.1** (sandbox).
