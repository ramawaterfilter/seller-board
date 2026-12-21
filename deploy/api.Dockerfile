# RCI API and sync worker image (one image, two commands; see docker-compose.server.yml).
# Build from the repository root: docker build -f deploy/api.Dockerfile -t rci-api .
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/api/src

WORKDIR /app

# Dependencies first so code changes do not re-install them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY api ./api
COPY scripts/run_sync_worker.py ./scripts/run_sync_worker.py

# Runtime user; /app/.tmp is the secrets volume (auth-secrets.json, connector-secrets/),
# the paths the app resolves relative to its working directory.
RUN useradd --system --uid 10001 --create-home rci && mkdir -p /app/.tmp && chown -R rci:rci /app
USER rci

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
