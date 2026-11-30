# syntax=docker/dockerfile:1.7
# One image for both services: the API and the Streamlit client run the same code
# with different commands (see docker-compose.yml). The syntax line above is what
# makes `RUN --mount=type=cache` work; without BuildKit the cache mount is ignored
# and the build falls back to the old behaviour (see docs/operations.md, "Build time").
FROM python:3.14-slim

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /bin/uv

WORKDIR /srv/app

# Dependencies first, so editing application code never invalidates this layer.
# The project itself is not installed: nothing imports it, and at run time the
# source is bind-mounted over /srv/app anyway.
COPY pyproject.toml uv.lock ./
# The uv cache lives in a BuildKit cache mount, not in the layer. Two consequences,
# both measured (spec 028): the ~6.4 GB of downloaded wheels no longer end up inside
# the image (the dependency layer was 13.6 GB, of which 6.4 GB was exactly this
# cache), and a rebuild after a lockfile change reuses those wheels instead of
# re-fetching the torch/CUDA stack from PyPI. Measured here: `uv sync` went from
# 10m41s of downloads to 31.7s with none, and an app-code-only rebuild takes ~8s.
# Add `,sharing=locked` only if two builds ever run concurrently against this cache.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project

COPY app/ ./app/
COPY streamlit_app.py streamlit_app_estimation_api.py ./
COPY .streamlit/ ./.streamlit/
# Session 7: the container needs the CLI scripts, the sample/seed data and the
# migration environment. docker-compose bind-mounts the repo anyway; these
# COPYs keep a standalone image functional.
COPY scripts/ ./scripts/
COPY data/ ./data/
COPY alembic/ ./alembic/
COPY alembic.ini ./

EXPOSE 8000 8501
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
