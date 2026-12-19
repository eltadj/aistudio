# Shared image for the FastAPI service and the Temporal worker.
# The worker overrides CMD in vercel.json. Keep FFmpeg available in both.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock README.md ./
COPY packages/core/ packages/core/
RUN uv sync --locked --no-dev --no-editable

COPY services/ services/
COPY config/ config/
COPY agents/prompts/ agents/prompts/
COPY alembic.ini ./
COPY migrations/ migrations/

# Vercel container services use port 80 by default, or an explicitly configured PORT.
CMD ["sh", "-c", "exec uvicorn services.api.main:app --host 0.0.0.0 --port \"${PORT:-80}\""]
