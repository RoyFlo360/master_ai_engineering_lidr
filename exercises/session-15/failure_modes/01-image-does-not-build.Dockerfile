# Failure mode #1 (BROKEN) — the image reinstalls every dependency on every code edit.
#
# The defect: the source tree is copied BEFORE `uv sync`, so the dependency layer is
# invalidated by any Python change and the next build re-resolves torch/CUDA from scratch.
# On this project that is minutes per edit (spec 028 measured 10m41s of downloads).
#
# The fix is ordering, not tooling: copy the manifests, sync, THEN copy the code.
FROM python:3.14-slim
WORKDIR /srv/app

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /bin/uv
COPY pyproject.toml uv.lock ./

# BROKEN: the whole app is copied here, above the sync...
COPY app/ ./app/

# ...so this layer is thrown away whenever any file under app/ changes.
RUN uv sync --frozen --no-install-project

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
