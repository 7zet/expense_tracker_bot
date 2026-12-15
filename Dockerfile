FROM node:24-slim AS webapp
WORKDIR /webapp
COPY webapp/package.json webapp/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY webapp ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Qo'ng'iroq kutubxonalari faqat "caller" ga kerak, shuning uchun alohida papkada
FROM build AS build-calls
RUN uv export --frozen --only-group calls --no-hashes -o /tmp/calls.txt && uv pip install --target /calls -r /tmp/calls.txt

FROM python:3.12-slim-trixie AS bot
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 BACKUP_DIR=/app/data/backups MPLCONFIGDIR=/tmp/matplotlib
# pg_dump versiyasi docker-compose.yml dagi Postgres'nikidan eski bo'lmasligi kerak (ikkalasi 17)
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 1000 --create-home bot && mkdir data && chown bot:bot data
COPY --from=build /app/.venv .venv
COPY config.py ./
COPY agent agent
COPY bot bot
COPY db db
COPY llm llm
COPY modules modules
COPY reports reports
COPY scheduler scheduler
COPY scripts scripts
COPY services services
USER bot
VOLUME /app/data
CMD ["python", "-m", "bot"]

FROM bot AS caller
COPY --from=build-calls /calls /calls
COPY calls calls
ENV PYTHONPATH=/calls
CMD ["python", "-m", "calls"]

FROM bot AS api
COPY api api
COPY --from=webapp /webapp/dist webapp/dist
CMD ["python", "-m", "api"]
