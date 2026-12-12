"""FastAPI app for the Mini App. Run: `uvicorn app.api.main:app`.

Caddy serves the built webapp and proxies `/api/*` and `/health` here (same origin, no CORS).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel
from redis.asyncio import Redis

from app.api.errors import install_error_handlers
from app.api.routes import build_api_router
from app.config import APP_NAME, APP_SLUG, get_settings
from app.db import create_engine, create_session_factory
from app.logging import get_logger, setup_logging
from app.services.fx import FxCache, FxContext, create_http_client, default_sources

log = get_logger(__name__)


class HealthResponse(BaseModel):
    status: str
    app: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    if not settings.bot_token.get_secret_value():
        log.warning("api.no_bot_token", hint="every Mini App request will get 401")
    engine = create_engine(settings)
    redis = Redis.from_url(settings.redis_url)
    http = create_http_client(settings.fx_http_timeout_sec)
    app.state.engine = engine
    app.state.redis = redis  # rate limits
    app.state.session_factory = create_session_factory(engine)
    # Moving a record to a space with another base currency retakes its FX snapshot.
    app.state.fx = FxContext(
        sources=default_sources(http, settings.cbu_rates_url, settings.frankfurter_rates_url),
        cache=FxCache(redis),
    )
    try:
        yield
    finally:
        await http.aclose()
        await redis.aclose()
        await engine.dispose()


def _operation_id(route: APIRoute) -> str:
    return route.operation_id or route.name


def create_app(*, docs: bool | None = None) -> FastAPI:
    """`docs`: serve OpenAPI and Swagger UI (default: everywhere but in production — the page
    loads scripts from a CDN on the Mini App's own origin)."""
    if docs is None:
        docs = not get_settings().is_prod
    app = FastAPI(
        title=f"{APP_NAME} API",
        version="0.1.0",
        description="Telegram Mini App API. Authenticate every request with "
        "`Authorization: tma <Telegram.WebApp.initData>`.",
        lifespan=lifespan,
        openapi_url="/api/openapi.json" if docs else None,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        generate_unique_id_function=_operation_id,
    )
    install_error_handlers(app)

    @app.get("/health", response_model=HealthResponse, tags=["system"], operation_id="health")
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", app=APP_SLUG)

    app.include_router(build_api_router())
    return app


app = create_app()
