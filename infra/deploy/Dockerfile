# syntax=docker/dockerfile:1.7
# One image for the studio API and the Lab worker (docs/deploy.md, M8-07a).
#   docker build -f infra/deploy/Dockerfile -t studio-api .
# API:    uvicorn services.api.main:app (the default command)
# Worker: python -m services.worker.main
# Behind a TLS-intercepting proxy, pass its CA bundle as a build secret (never baked in):
#   docker build --secret id=extra_ca,src=/path/to/ca-bundle.crt ...
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON=python3.12 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

# Python 3.12 is Ubuntu 24.04's own; FFmpeg probes media and draws thumbnails (M2-02).
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3.12 python3.12-venv ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

WORKDIR /app
# Dependencies first (cached while only the code changes).
COPY pyproject.toml uv.lock ./
COPY packages/core/pyproject.toml packages/core/pyproject.toml
RUN --mount=type=secret,id=extra_ca \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --no-install-workspace

COPY packages/core packages/core
COPY services services
COPY migrations migrations
COPY alembic.ini ./
COPY config config
COPY agents agents
COPY scripts scripts
RUN --mount=type=secret,id=extra_ca \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev \
    && useradd --system --uid 10001 --home-dir /app studio

ENV PATH="/app/.venv/bin:$PATH" \
    STUDIO_ENV=prod \
    LOG_JSON=true \
    CONFIG_DIR=/app/config \
    PROMPTS_DIR=/app/agents/prompts
USER studio
EXPOSE 8000
CMD ["uvicorn", "services.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
