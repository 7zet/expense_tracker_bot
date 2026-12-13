"""FastAPI ilovasi: /api endpointlari va Mini App'ning statik fayllari."""

import logging
from pathlib import Path

from aiogram.exceptions import TelegramAPIError
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware

from api.auth import AuthError
from api.deps import Forbidden, State, TooMany
from api.routers import account, money, things, work
from api.schemas import ErrorOut
from services.errors import Ambiguous, Conflict, NotFound, ServiceError

log = logging.getLogger("api")

SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
    # style 'unsafe-inline': grafik kutubxonasi style atributlarini ishlatadi. Skript faqat o'zimizniki va Telegram'niki
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors https://web.telegram.org https://*.telegram.org"
    ),
}


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, **extra}}, status)


async def _service_error(_: Request, error: ServiceError) -> JSONResponse:
    match error:
        case NotFound():
            return _error(404, "not_found", str(error))
        case Conflict():
            return _error(409, "conflict", str(error))
        case Ambiguous():
            return _error(409, "ambiguous", str(error), candidates=error.candidates)
    return _error(422, "invalid_input", str(error))


async def _auth_error(_: Request, error: AuthError) -> JSONResponse:
    return _error(401, "unauthorized", str(error))


async def _forbidden(*_) -> JSONResponse:
    return _error(403, "forbidden", "Bu shaxsiy bot. Ruxsat kerak bo'lsa, bot egasiga murojaat qiling")


async def _too_many(*_) -> JSONResponse:
    return _error(429, "too_many", "So'rovlar juda ko'p. Bir daqiqadan keyin urinib ko'ring")


async def _bad_request(_: Request, error: RequestValidationError) -> JSONResponse:
    fields = ", ".join(sorted({str(e["loc"][-1]) for e in error.errors()}))
    return _error(422, "invalid_input", f"Noto'g'ri qiymat: {fields}")


async def _http_error(_: Request, error: HTTPException) -> JSONResponse:
    return _error(error.status_code, "not_found" if error.status_code == 404 else "http", "So'rov topilmadi")


async def _telegram_error(_: Request, error: TelegramAPIError) -> JSONResponse:
    log.warning("telegramga yuborilmadi: %s", type(error).__name__)
    return _error(502, "telegram", "Botga yuborib bo'lmadi. Bot bilan chat ochiqligini tekshirib, qayta urining")


async def _unexpected(request: Request, error: Exception) -> JSONResponse:
    log.error("api xatosi %s %s", request.method, request.url.path, exc_info=error)
    return _error(500, "internal", "Kutilmagan xato yuz berdi. Birozdan keyin urinib ko'ring")


def create_app(state: State | None = None) -> FastAPI:
    """state bo'lmasa, faqat sxema uchun (python -m api.openapi)."""
    app = FastAPI(title="Videograf ilova API", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.api = state
    for kind, handler in (
        (ServiceError, _service_error), (AuthError, _auth_error), (Forbidden, _forbidden), (TooMany, _too_many),
        (RequestValidationError, _bad_request), (HTTPException, _http_error),
        (TelegramAPIError, _telegram_error), (Exception, _unexpected),
    ):
        app.add_exception_handler(kind, handler)

    app.add_middleware(GZipMiddleware, minimum_size=1000)
    if state and state.config.cors_origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=list(state.config.cors_origins),
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        )

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    errors = {code: {"model": ErrorOut} for code in (401, 403, 404, 409, 422, 429)}
    root = APIRouter(prefix="/api", responses=errors)

    @root.get("/health", include_in_schema=False)
    async def health():
        async with state.db.read() as conn:
            await conn.execute("SELECT 1")
        return {"ok": True}

    for module in (account, work, money, things):
        root.include_router(module.router)
    app.include_router(root)
    if state:
        _serve_webapp(app, state.config.webapp_dir.resolve())
    return app


def _serve_webapp(app: FastAPI, folder: Path) -> None:
    @app.get("/{path:path}", include_in_schema=False)
    async def webapp(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        file = (folder / path).resolve()
        if path and file.is_relative_to(folder) and file.is_file():
            # assets/ dagi fayl nomida mazmunining hashi bor: o'zgarsa, nomi ham o'zgaradi
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        if path.startswith("assets/") or not (folder / "index.html").is_file():
            raise HTTPException(404)
        return FileResponse(folder / "index.html", headers={"Cache-Control": "no-cache"})
