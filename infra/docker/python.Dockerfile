FROM python:3.12-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /uvx /bin/

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock README.md ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY apps/worker ./apps/worker
COPY apps/mcp ./apps/mcp
COPY scripts ./scripts

RUN uv sync --frozen --no-dev

FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    ODP_SCHEMA_DIR="/app/schema"

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /usr/sbin/nologin odp \
    && mkdir -p /var/lib/odp/imports \
    && chown -R odp:odp /var/lib/odp

WORKDIR /app

# The demo seeds generate deterministic CSV sources under /app/demo-data.
RUN mkdir -p /app/demo-data \
    && chown -R odp:odp /app/demo-data

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/packages ./packages
COPY --from=builder /app/apps/api ./apps/api
COPY --from=builder /app/apps/worker ./apps/worker
COPY --from=builder /app/apps/mcp ./apps/mcp
COPY --from=builder /app/scripts ./scripts
COPY schema ./schema
COPY pyproject.toml uv.lock ./

USER odp

EXPOSE 8000 8001
