FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/database/pyproject.toml src/database/
COPY src/backend/pyproject.toml  src/backend/
COPY src/frontend/pyproject.toml src/frontend/
COPY src/clip/pyproject.toml     src/clip/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package pixie-web --no-install-workspace
COPY src/frontend src/frontend
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package pixie-web --no-editable

FROM python:3.12-slim-bookworm
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
# munkafolyamatok, időkorlát, naplózás és a Prometheus-végpont: pixie_web/gunicorn_conf.py
CMD ["gunicorn", "-c", "python:pixie_web.gunicorn_conf", "pixie_web:create_app()"]
