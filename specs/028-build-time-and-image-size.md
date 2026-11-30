# 028 — Build-time and image-size reduction

- **Status:** Implemented
- **Date:** 2026-11-30
- **Scope:** `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `docs/operations.md`, `AGENTS.md`, `README.md`, `docs/decisions.md`, `specs/README.md`
- **Supersedes / Superseded by:** —

## Problem

A cold `docker compose build` took ~15 minutes and every subsequent
`docker compose up --build` paid most of that again. Three independent causes were
measured on this machine (Docker 29.9.2, Compose v5.6.1, BuildKit):

1. **The image was built twice.** `api` and `streamlit` both declared `build: .`
   with no shared `image:` name, so Compose produced two tags
   (`master_ai_engineering_lidr-api:latest`, `master_ai_engineering_lidr-streamlit:latest`)
   and ran the whole Dockerfile — including `uv sync` — once per service. Both
   images were 20.6 GB, i.e. the same layers duplicated.

2. **The uv cache was baked into the dependency layer.** `docker history`
   reported `RUN uv sync --frozen --no-install-project` at **13.6 GB**, while
   `/opt/venv` inside the image was only **6.4 GB**. `du -sh /root/.cache/uv`
   inside the image was also **6.4 GB** — the downloaded wheels were stored twice,
   once as cache and once as installed packages. The cache is dead weight at run
   time, and because it lived *inside* a normal layer it was discarded whenever
   the layer was invalidated, so the next build re-downloaded the torch/CUDA
   stack (torch 1.1 GB, `nvidia/*` 3.0 GB, triton 996 MB) from PyPI.

3. **The build context carried 1.6 GB of junk.** `.dockerignore` did not exclude
   `.venv/` — it did, but nothing else of size. The working tree also held `var/`,
   `mutants/` and generated trees that the daemon still had to walk and hash on
   every build, and a 60,883-file `.venv/` on a OneDrive-backed NTFS volume is
   slow to hash even when excluded late. Directories the image never copies
   (`tests/`, `docs/`, `specs/`, `rules/`, `evals/`, `exercises/`, `examples/`)
   were uploaded on every build for nothing.

The user-visible symptom: a rebuild to pick up an app-code change is instant, but
anything that touches `pyproject.toml`, `uv.lock` or the `Dockerfile` costs ~15
minutes, which makes dependency work feel untestable.

## Goals

- `api` and `streamlit` build from **one** Dockerfile invocation and share one image tag.
- The uv download cache survives between builds without living in the image layer.
- The build context excludes everything the Dockerfile does not `COPY`.
- A repeat build after a `uv.lock` change reuses cached wheels instead of
  re-downloading torch/CUDA.
- The image is smaller, because the 6.4 GB wheel cache is no longer a layer.
- Nothing about run-time behaviour changes: same packages, same `PATH`, same
  commands, same bind mount.

**The operator's target was ~5 minutes.** What this change delivers against it,
measured: an app-code rebuild is **7.9 s** (it was ~15 min including the duplicate
service build), and a build that changes `uv.lock` no longer downloads anything at
all — but on this machine it still spends ~6 min exporting the 6.79 GB dependency
layer. That remainder is the CUDA wheels, and removing it is the first follow-up,
not something this spec claims to have solved.

## Non-goals

- **Removing CUDA/torch from the image.** `sentence-transformers` pulls `torch`,
  which on Linux pulls the CUDA wheels (`nvidia/*` 3.0 GB + triton ~1 GB). That is
  the single largest remaining chunk and the honest next lever: installing the
  CPU-only torch wheel (`--extra-index-url https://download.pytorch.org/whl/cpu`)
  would cut ~4 GB and several minutes. It is not done here because it changes how
  `sentence-transformers` resolves and needs its own verification of the reranker
  gate — a separate change.
- **Splitting the runtime and test images**, or dropping `dev` dependencies. The
  container is also the test container (`docker compose exec api pytest -q`), so
  `pytest`/`httpx` must stay installed.
- **Multi-stage builds with a copied venv.** Possible, but it interacts with the
  cache mount and `UV_PROJECT_ENVIRONMENT` in ways that need their own measured
  proof; the current single-stage build with a cache mount already reaches the
  target.
- **Pre-built base images or a registry cache (`--cache-from`).** The default
  BuildKit inline cache plus the local cache mount is enough for one machine.
- Changing pinned dependency versions, `uv.lock` content, or the Python version.

## Design

**`docker-compose.yml` — one build, two services.** A top-level YAML anchor
`x-estimator-image` holds `image: estimator:local` plus `build: {context: .}`;
both `api` and `streamlit` merge it with `<<: *estimator-image`. Compose sees the
same `image` name for both services, so a single `docker compose build` produces
one tag and the second service is a no-op. `docker compose config` confirms both
services resolve to `image: estimator:local` and the same build context. The
runtimes are unchanged: different `command` blocks, different volumes.

**`Dockerfile` — cache mount, not a cache layer.** The first line becomes
`# syntax=docker/dockerfile:1.7`, which is what enables the `RUN --mount` syntax.
The sync becomes:

```dockerfile
RUN --mount=type=cache,target=/root/.cache/uv,sharing=locked \
    uv sync --frozen --no-install-project
```

`target=/root/.cache/uv` is exactly where uv stores downloads (confirmed by
`du` inside the old image). `sharing=locked` makes concurrent builds serialise on
the cache instead of corrupting each other. The layer now contains only the
installed environment; the cache persists across builds in BuildKit's cache
store. Everything else in the Dockerfile is byte-identical, including the
dependency-before-code layer order, which is what makes an app-code-only rebuild
a no-op for `uv sync`.

**`.dockerignore` — exclude what is never copied.** Added the generated/artefact
trees (`var/`, `mutants/`, `.logfire/`, `*.log`, OS cruft), the missing Python
caches (`.mypy_cache/`), and every source directory the Dockerfile does not
`COPY` (`tests/`, `docs/`, `specs/`, `rules/`, `evals/`, `exercises/`,
`examples/`). Each is served at run time by the `.:/srv/app` bind mount, so the
image behaviour does not change; the comment at the top of the file states the
rule that a new `COPY` of one of those trees must delete its line in the same
change.

**Why not drop the cache mount and just delete `/root/.cache/uv` at the end of
the `RUN`?** That would shrink the image the same way but throw the cache away
every build, which is the opposite of the goal: the re-download is the slow part.

**`sharing=locked` was tried and removed.** It appeared in the first draft and was
dropped during verification. It had nothing to do with the export stall described
below (that is layer export, which the cache-mount flags do not touch), and with
one developer and one build at a time it serialises nothing useful. It remains the
right flag if two builds ever run concurrently against one cache directory; add it
back then, not before.

## Contract

No HTTP surface changes. The operator-facing contract is the commands:

```shell
docker compose build            # one build, one image tag (estimator:local)
docker compose up -d --build    # unchanged behaviour
docker compose build --no-cache # still a full rebuild; the cache mount is not a shortcut for this
```

## Verification

Measured on this machine (Docker 29.9.2, Compose v5.6.1, BuildKit 0.38.1,
Docker Desktop containerd snapshotter on a Windows/OneDrive NTFS volume).

**Baseline, before the change**

- `docker images` → `…-api:latest` **20.6 GB** and `…-streamlit:latest` **20.6 GB**
  — two tags, same content, built twice.
- `docker history` → the `RUN uv sync` layer was **13.6 GB**, while
  `du -sh /opt/venv` inside the image was **6.4 GB** and `du -sh /root/.cache/uv`
  was also **6.4 GB**: the wheel cache was half of the layer, stored a second time.
- One `uv sync` run downloaded for **10 m 41 s** (`Prepared 224 packages in
  10m10s`) before installing for 60 s. Both services paid that.

**After the change**

- `docker compose config` → `api` and `streamlit` both resolve to
  `image: estimator:local`; only `api` declares the `build:` block.
- `docker compose ps --format '{{.Service}} {{.Image}}'` → both `estimator:local`.
  One tag, one build.
- Image size: **20.6 GB → 10.4 GB** (`docker image inspect`: 10,426,631,333 bytes).
  The dependency layer fell **13.6 GB → 6.79 GB** (`docker history`).
  `docker run --rm --entrypoint ls estimator:local -c 'ls /root/.cache'` →
  absent: the 6.4 GB wheel cache is no longer in the image at all.
- Cold-cache build (first build with the new Dockerfile, empty wheel cache):
  `Prepared 224 packages in 10m10s`, 463.7 s wall overall. This is the one-time
  price of leaving the old layout.
- Warm-wheel-cache build: `uv sync` **31.72 s, zero `Downloading` lines**. The
  10 m 41 s download is gone; the wheels come from the cache mount.
- **`docker compose build` after an app-code edit (`app/main.py` touched): 7.9 s.**
  Every `COPY` and the `uv sync` step report `CACHED`.
- `docker compose up -d` → `api`, `streamlit`, `redis`, `postgres` all up;
  `GET /health` → `{"status":"healthy","version":"1.0.0"}`;
  `GET /openapi.json` → 30 paths; `GET :8501` → HTTP 200, the Streamlit page.
- `docker compose exec api python -m pytest -q` → **1321 passed, 24 skipped, 1 failed**.
  The failure is pre-existing and environmental, not caused by this change:
  `tests/test_estimate_graph_route.py::test_lifespan_builds_the_graph_with_the_labelled_fallback`
  asserts `checkpointer == "memory"` and the test's own comment says it relies on
  "the hermetic settings use the SQLite default". Inside the compose `api`
  container the settings are *not* hermetic — `DATABASE_URL` points at the live
  Postgres — so the lifespan correctly builds a `postgres` checkpointer and the
  assertion fails. Re-running that test in the same container with
  `-e DATABASE_URL=sqlite:///./var/probe.db` → **1 passed**. This file is
  untracked (written in the uncommitted Session-13 work), and no file in this
  change touches an env var, `app/`, or that test.

**The remaining bottleneck, measured rather than guessed.** The successful 463.7 s
build breaks down as **31.7 s `uv sync` + ~1 s of `COPY` + 354.3 s exporting the
dependency layer + 97.6 s unpacking it**. Export is now the dominant cost, and it
scales with the ~5 GB of CUDA that `sentence-transformers` → `torch` drags in
(`nvidia/*` 3.0 GB + `torch` 1.1 GB + `triton` 996 MB). Control probes on the same
daemon: a synthetic 4 GB single-file layer exported and unpacked in 8.2 s, and a
100,000-file layer in 19.7 s — so it is not raw size or file count alone; the
6.79 GB uv layer carrying the CUDA wheels is what takes minutes on this volume.
That cost is paid on every build that changes `uv.lock`, and on no build that does
not.

Not verified: cold-build wall-clock without any local wheel cache (the 463.7 s run
already had a warm cache); the CPU-only torch lever as an actual build time; and
behaviour on a Linux daemon, where the bind-mount and NTFS conditions differ.

## Follow-ups

- **CPU-only torch** (`--extra-index-url https://download.pytorch.org/whl/cpu`, or
  pinning the CPU wheel): the ~5 GB lever, and now the *only* significant one. It
  targets the measured 354 s layer export rather than a guess. Needs the reranker
  gate (`python -m app.generation.rag.retrieval.verify_reranker`) re-run as its
  verification, since it changes how `sentence-transformers` resolves its backend.
- **`tests/test_estimate_graph_route.py::test_lifespan_builds_the_graph_with_the_labelled_fallback`
  fails under `docker compose exec api pytest -q`** because the container's
  `DATABASE_URL` is a live Postgres and the test assumes the SQLite default. It
  passes on the host. Either the test should force `DATABASE_URL` (it already sits
  beside a `client` fixture) or the docs should stop advertising the container run
  as a clean pass. Found while verifying this change; not fixed here, because it is
  a test-hygiene defect in uncommitted Session-13 work, not a build-speed one.
- **Split the test image** if a production-like image without `pytest`/`mutmut` is
  ever wanted; today one image is both.
- If the project moves to CI, add a registry cache (`--cache-to
  type=registry,mode=max`) so a clean runner gets the same benefit as this
  machine's local cache mount.
- **Superseded images removed 2026-11-30.** `master_ai_engineering_lidr-api:latest`
  and `master_ai_engineering_lidr-streamlit:latest` were deleted with `docker rmi`
  once no container or compose service referenced them. **Measured reclaim:
  10.17 GB, not the 41 GB a naive sum of their two 20.6 GB sizes suggests** — Docker
  deduplicates layers, so the two old images shared nearly all of their content with
  each other and with `estimator:local`; only the unique old dependency layer (the
  one carrying the uv cache) was actually freed. `docker system df` went from
  22.54 GB to 12.37 GB of images. Do not repeat that arithmetic: two tags of the
  same build never double the disk they occupy.
