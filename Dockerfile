# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim@sha256:9e39bc6371dd6bbbff46f98f7228ad4aa0ba50a4082055908b4344f205c49e00 AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

ARG COLLECTOR_VERSION
ENV SETUPTOOLS_SCM_PRETEND_VERSION=${COLLECTOR_VERSION}

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE.md ./
COPY src ./src
RUN test -n "$COLLECTOR_VERSION"
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --no-dev --group container --frozen --no-editable

FROM gcr.io/distroless/python3-debian13:nonroot@sha256:ea9e345788506e3b546f48ac256f461ab4c98bd08360878ae27fb1ec500304f0 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/.venv/lib/python3.13/site-packages \
    LOG_CONTAINER=true \
    RUNTIME__LOG_PATH=/app/logs \
    DESTINATION__BLOODHOUNDENTERPRISE__COLLECTOR_NAME=github

COPY --from=builder --chown=nonroot:nonroot /app /app
WORKDIR /app

FROM base AS cli
ENTRYPOINT ["python", "-m", "openhound"]
CMD ["--help"]

FROM base AS enterprise
ENTRYPOINT ["python", "src/scheduler.py"]
