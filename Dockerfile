# syntax=docker/dockerfile:1.7
# One Dockerfile, four targets:
#   runtime      -> bot, api, worker-jobs, migrate
#   caddy        -> HTTPS reverse proxy + the built Mini App (webapp/, built in a node stage)
#   runtime-stt  -> worker-stt (adds the `stt` dependency group + ffmpeg)
#   stt-tools    -> one-off model conversion / STT benchmark (`make stt-models`, `make
#                   stt-benchmark`): + `stt-convert` (CPU-only torch, transformers, ctranslate2,
#                   jiwer) and scripts/. Never built in CI; it can also run worker-stt with the
#                   transformers fallback (STT_IMAGE_TARGET=stt-tools).

ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------- base
FROM python:${PYTHON_VERSION}-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:${PATH}"
WORKDIR /app

# ---------------------------------------------------------------- builders
FROM base AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --no-install-project

FROM builder AS builder-stt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group stt --no-install-project

FROM builder AS builder-stt-tools
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group stt --group stt-convert --no-install-project

# ---------------------------------------------------------------- runtime
FROM base AS runtime
RUN groupadd --system app && useradd --system --gid app --home-dir /app app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app alembic ./alembic
COPY --chown=app:app app ./app
USER app
CMD ["python", "-m", "app.bot.main"]

# ---------------------------------------------------------------- runtime-stt
FROM base AS runtime-stt
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system app && useradd --system --gid app --home-dir /app app \
    && mkdir -p /models && chown app:app /models
COPY --from=builder-stt /opt/venv /opt/venv
COPY --chown=app:app app ./app
USER app
CMD ["arq", "app.workers.stt.WorkerSettings"]

# ---------------------------------------------------------------- stt-tools
FROM base AS stt-tools
ENV HF_HOME=/models/.cache/huggingface
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system app && useradd --system --gid app --home-dir /app app \
    && mkdir -p /models && chown app:app /models
COPY --from=builder-stt-tools /opt/venv /opt/venv
COPY --chown=app:app app ./app
COPY --chown=app:app scripts ./scripts
USER app
CMD ["python", "scripts/convert_stt_models.py"]

# ---------------------------------------------------------------- webapp (Mini App) build
FROM node:22-alpine AS webapp-build
WORKDIR /webapp
COPY webapp/package.json webapp/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY webapp/ ./
RUN npm run build

# ---------------------------------------------------------------- caddy (+ static Mini App)
FROM caddy:2-alpine AS caddy
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=webapp-build /webapp/dist /srv/webapp
