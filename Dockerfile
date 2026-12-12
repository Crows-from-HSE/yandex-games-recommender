FROM oven/bun:1.4.4-slim AS frontend-build

WORKDIR /build/frontend
COPY frontend/package.json frontend/bun.lock ./
RUN bun install --frozen-lockfile
COPY frontend/ ./
RUN bun run build


FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /uvx /usr/local/bin/

# libgomp1 нужен для LightGBM в Linux slim-образе
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --group serve --no-install-project
COPY src/ ./src/
RUN uv sync --frozen --no-dev --group serve

COPY --from=frontend-build /build/frontend/dist /app/frontend/dist

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home /app --shell /usr/sbin/nologin app \
    && mkdir -p /app/artifacts /app/data \
    && chown -R app:app /app/artifacts /app/data

ENV PATH="/app/.venv/bin:$PATH" \
    ARTIFACTS_DIR=/app/artifacts \
    DB_PATH=/app/data/app.sqlite3 \
    FRONTEND_DIST=/app/frontend/dist \
    PYTHONUNBUFFERED=1

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

CMD ["uvicorn", "recommender.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
