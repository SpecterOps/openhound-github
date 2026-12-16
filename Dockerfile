# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd AS runtime-base
USER 65532:65532

FROM runtime-base AS builder
COPY --from=uv /uv /usr/local/bin/uv

ARG PYTHON_VERSION=3.13.14
ENV UV_PYTHON=${PYTHON_VERSION} \
    UV_PYTHON_INSTALL_DIR=/home/nonroot/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN --mount=type=cache,target=/home/nonroot/.cache/uv,uid=65532,gid=65532 \
    ["uv", "python", "install", "--no-bin"]
ENV UV_PYTHON_DOWNLOADS=never

ARG COLLECTOR_VERSION
ENV SETUPTOOLS_SCM_PRETEND_VERSION=${COLLECTOR_VERSION}

COPY --chown=65532:65532 pyproject.toml uv.lock README.md LICENSE.md /app/
COPY --chown=65532:65532 src/ /app/src/
WORKDIR /app
RUN ["uv", "run", "--no-project", "python", "-c", "import os; assert os.environ.get('SETUPTOOLS_SCM_PRETEND_VERSION'), 'COLLECTOR_VERSION is required'"]
RUN --mount=type=cache,target=/home/nonroot/.cache/uv,uid=65532,gid=65532 \
    ["uv", "sync", "--no-dev", "--group", "container", "--frozen", "--no-editable"]
RUN ["/app/.venv/bin/python", "-c", "from pathlib import Path; state = Path('/home/nonroot/state'); (state / 'runs').mkdir(parents=True, mode=0o700); (state / 'logs').mkdir(mode=0o700); (state / 'work').mkdir(mode=0o700)"]

FROM runtime-base AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:${PATH}" \
    OPENHOUND_DEFAULT_RUNS_DIRECTORY=/var/lib/openhound/runs \
    LOG_CONTAINER=true \
    RUNTIME__LOG_PATH=/app/logs \
    DESTINATION__BLOODHOUNDENTERPRISE__COLLECTOR_NAME=github

COPY --from=builder --chown=0:0 /home/nonroot/python /home/nonroot/python
COPY --from=builder --chown=0:0 /app /app
COPY --from=builder --chown=65532:65532 /home/nonroot/state/runs /var/lib/openhound/runs
COPY --from=builder --chown=65532:65532 /home/nonroot/state/logs /app/logs
WORKDIR /app

FROM base AS cli
COPY --from=builder --chown=65532:65532 /home/nonroot/state/work /var/lib/openhound/work
WORKDIR /var/lib/openhound/work
ENV DLT_PROJECT_DIR=/app
ENTRYPOINT ["/app/.venv/bin/python", "-m", "openhound"]
CMD ["--help"]

FROM base AS enterprise
ENTRYPOINT ["/app/.venv/bin/python", "/app/src/scheduler.py"]
