"""API error model: every error body is `{"code": "...", "message": "..."}` (see ErrorOut).

Service exceptions are translated here, so routes stay free of try/except boilerplate.
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api.init_data import InitDataError
from app.api.schemas import ErrorOut
from app.domain.permissions import PermissionDeniedError
from app.services.errors import (
    InvalidInputError,
    NotFoundError,
    ServiceError,
    SpaceArchivedError,
)


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    headers = {401: {"WWW-Authenticate": "tma"}, 429: {"Retry-After": "60"}}.get(status_code)
    return JSONResponse(
        ErrorOut(code=code, message=message).model_dump(), status_code=status_code, headers=headers
    )


# Documented on every authenticated route.
ERROR_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    401: {"model": ErrorOut, "description": "initData missing, invalid or expired"},
    403: {"model": ErrorOut, "description": "Not registered / not allowed"},
    404: {"model": ErrorOut, "description": "Not found (or not a member of the space)"},
    422: {"model": ErrorOut, "description": "Invalid input"},
    429: {"model": ErrorOut, "description": "Too many requests (per user and minute)"},
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Names of the fields only: the submitted values are not echoed back.
        fields = sorted({".".join(str(part) for part in e["loc"][1:]) for e in exc.errors()})
        names = ", ".join(f for f in fields if f)
        return error_response(422, "invalid_input", f"invalid {names or 'request'}"[:200])

    @app.exception_handler(HTTPException)
    async def _http(_request: Request, exc: HTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "bad_request")
        return error_response(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, _exc: Exception) -> JSONResponse:
        return error_response(500, "internal_error", "unexpected error")  # logged by uvicorn

    @app.exception_handler(InitDataError)
    async def _init_data(_request: Request, exc: InitDataError) -> JSONResponse:
        return error_response(401, exc.code.value, str(exc))

    @app.exception_handler(PermissionDeniedError)
    async def _forbidden(_request: Request, exc: PermissionDeniedError) -> JSONResponse:
        return error_response(403, "forbidden", f"not allowed: {exc.action.value}")

    @app.exception_handler(ServiceError)
    async def _service(_request: Request, exc: ServiceError) -> JSONResponse:
        if isinstance(exc, NotFoundError):
            return error_response(404, "not_found", "not found")
        if isinstance(exc, SpaceArchivedError):
            return error_response(409, "space_archived", "the space is archived")
        if isinstance(exc, InvalidInputError):
            return error_response(422, "invalid_input", f"invalid {exc}")
        return error_response(400, "bad_request", type(exc).__name__)
