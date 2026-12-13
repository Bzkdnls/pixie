FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/database/pyproject.toml src/database/
COPY src/backend/pyproject.toml  src/backend/
COPY src/frontend/pyproject.toml src/frontend/
COPY src/clip/pyproject.toml     src/clip/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package pixie-api --no-install-workspace
COPY src/backend src/backend
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package pixie-api --no-editable

FROM python:3.15-slim-bookworm
# biztonsági frissítések: az alap-image címkéje ritkábban frissül, mint a Debian-csomagok
# (a CI Trivy-kapuja a javítható HIGH/CRITICAL sebezhetőségeknél megállítja a kiadást)
RUN apt-get update && apt-get -y upgrade --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
# egy worker: a CLIP háttérfeladat folyamatonként egyszer fut
CMD ["uvicorn", "pixie_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
