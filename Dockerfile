FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 DB_PATH=/app/data/bot.db MPLCONFIGDIR=/tmp/matplotlib
RUN useradd --uid 1000 --create-home bot && mkdir data && chown bot:bot data
COPY --from=build /app/.venv .venv
COPY config.py ./
COPY agent agent
COPY bot bot
COPY db db
COPY reports reports
COPY scheduler scheduler
COPY scripts scripts
COPY services services
USER bot
VOLUME /app/data
CMD ["python", "-m", "bot"]
