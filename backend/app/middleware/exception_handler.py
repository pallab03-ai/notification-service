"""Global FastAPI exception handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError
from starlette import status as starlette_status
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.errors import ErrorCode, ErrorDetail, ErrorPayload
from app.schemas.response import APIResponse

logger = logging.getLogger("app.middleware.exception_handler")


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "-"


def _json(
    request: Request,
    status_code: int,
    success: bool,
    message: str,
    data: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    envelope = APIResponse[Any](
        success=success,
        message=message,
        data=data,
    )
    response_headers = {"X-Request-ID": _request_id(request)}
    if headers:
        response_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(mode="json"),
        headers=response_headers,
    )


def _http_code(exc: HTTPException | StarletteHTTPException) -> str:
    mapping = {
        starlette_status.HTTP_400_BAD_REQUEST: ErrorCode.VALIDATION_ERROR,
        starlette_status.HTTP_401_UNAUTHORIZED: ErrorCode.UNAUTHORIZED,
        starlette_status.HTTP_403_FORBIDDEN: ErrorCode.FORBIDDEN,
        starlette_status.HTTP_404_NOT_FOUND: ErrorCode.NOT_FOUND,
        starlette_status.HTTP_405_METHOD_NOT_ALLOWED: ErrorCode.METHOD_NOT_ALLOWED,
        starlette_status.HTTP_409_CONFLICT: ErrorCode.CONFLICT,
        starlette_status.HTTP_429_TOO_MANY_REQUESTS: ErrorCode.RATE_LIMITED,
    }
    return mapping.get(exc.status_code, ErrorCode.HTTP_ERROR)


def _validation_error_details(errors: list[dict[str, Any]]) -> list[ErrorDetail]:
    details: list[ErrorDetail] = []
    for raw in errors:
        loc = raw.get("loc") or ()
        field = ".".join(str(part) for part in loc) if loc else None
        message = raw.get("msg") or "Invalid value."
        details.append(
            ErrorDetail(
                code=ErrorCode.VALIDATION_ERROR,
                message=message,
                field=field,
            )
        )
    if not details:
        details.append(
            ErrorDetail(
                code=ErrorCode.VALIDATION_ERROR,
                message="Request payload is invalid.",
            )
        )
    return details


def register_exception_handlers(app: FastAPI) -> None:
    """Attach every global exception handler to ``app``."""

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        code = _http_code(exc)
        message = exc.detail if isinstance(exc.detail, str) and exc.detail else "HTTP error."
        logger.warning(
            "HTTP exception",
            extra={
                "request_id": _request_id(request),
                "method": request.method,
                "path": request.url.path,
                "status_code": exc.status_code,
            },
        )
        return _json(
            request,
            status_code=exc.status_code,
            success=False,
            message=str(message),
            data=ErrorPayload(
                errors=[ErrorDetail(code=code, message=str(message))]
            ).model_dump(mode="json"),
        )

    @app.exception_handler(HTTPException)
    async def fastapi_http_exception_handler(
        request: Request,
        exc: HTTPException,
    ) -> JSONResponse:
        # FastAPI dispatches HTTPException before StarletteHTTPException, so
        # this is the primary handler for client-thrown HTTPException.
        return await http_exception_handler(request, exc)  # type: ignore[arg-type]

    @app.exception_handler(RequestValidationError)
    async def request_validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details = _validation_error_details(list(exc.errors()))
        logger.info(
            "Request validation error",
            extra={
                "request_id": _request_id(request),
                "method": request.method,
                "path": request.url.path,
                "error_count": len(details),
            },
        )
        return _json(
            request,
            status_code=starlette_status.HTTP_422_UNPROCESSABLE_CONTENT,
            success=False,
            message="Request validation failed.",
            data=ErrorPayload(errors=details).model_dump(mode="json"),
        )

    @app.exception_handler(PydanticValidationError)
    async def pydantic_validation_exception_handler(
        request: Request,
        exc: PydanticValidationError,
    ) -> JSONResponse:
        details = _validation_error_details(
            [
                {
                    "loc": list(e.get("loc", ())),
                    "msg": e.get("msg", "Invalid value."),
                }
                for e in exc.errors()
            ]
        )
        logger.info(
            "Pydantic validation error",
            extra={
                "request_id": _request_id(request),
                "method": request.method,
                "path": request.url.path,
                "error_count": len(details),
            },
        )
        return _json(
            request,
            status_code=starlette_status.HTTP_422_UNPROCESSABLE_CONTENT,
            success=False,
            message="Data validation failed.",
            data=ErrorPayload(errors=details).model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        # Log the full traceback server-side; do NOT return it to the client.
        logger.exception(
            "Unhandled exception",
            extra={
                "request_id": _request_id(request),
                "method": request.method,
                "path": request.url.path,
                "exception_type": exc.__class__.__name__,
            },
        )
        return _json(
            request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            success=False,
            message="Internal server error.",
            data=ErrorPayload(
                errors=[
                    ErrorDetail(
                        code=ErrorCode.INTERNAL_ERROR,
                        message="An unexpected error occurred. Please try again later.",
                    )
                ]
            ).model_dump(mode="json"),
        )
