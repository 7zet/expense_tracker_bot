"""FastAPI app for the Mini App. Run: `uvicorn app.api.main:app`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from app.config import APP_NAME, APP_SLUG, get_settings
from app.db import create_engine, create_session_factory
from app.logging import setup_logging


class HealthResponse(BaseModel):
    status: str
    app: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    try:
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title=f"{APP_NAME} API", version="0.0.1", lifespan=lifespan)

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", app=APP_SLUG)

    return app


app = create_app()
