"""Request-logging middleware."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

logger = logging.getLogger("app.middleware.request_logging")

REQUEST_ID_HEADER = "X-Request-ID"
FORWARDED_FOR_HEADER = "x-forwarded-for"
REAL_IP_HEADER = "x-real-ip"


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """ASGI middleware that logs every request/response pair."""

    def __init__(self, app: ASGIApp, logger_name: str = "app.middleware.request_logging") -> None:
        super().__init__(app)
        self._logger = logging.getLogger(logger_name)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        start = time.perf_counter()
        request_id = self._resolve_request_id(request)
        request.state.request_id = request_id

        client_ip = self._resolve_client_ip(request)
        method = request.method
        path = request.url.path
        query = request.url.query

        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            self._logger.exception(
                "Unhandled error processing request",
                extra={
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "query": query,
                    "client_ip": client_ip,
                    "duration_ms": duration_ms,
                },
            )
            raise

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id

        self._logger.info(
            "Request completed",
            extra={
                "request_id": request_id,
                "method": method,
                "path": path,
                "query": query,
                "status_code": response.status_code,
                "client_ip": client_ip,
                "duration_ms": duration_ms,
            },
        )
        return response

    @staticmethod
    def _resolve_request_id(request: Request) -> str:
        incoming = request.headers.get(REQUEST_ID_HEADER)
        if incoming and 1 <= len(incoming) <= 128:
            return incoming
        return str(uuid.uuid4())

    @staticmethod
    def _resolve_client_ip(request: Request) -> str:
        forwarded_for = request.headers.get(FORWARDED_FOR_HEADER)
        if forwarded_for:
            first = forwarded_for.split(",")[0].strip()
            if first:
                return first
        real_ip = request.headers.get(REAL_IP_HEADER)
        if real_ip:
            return real_ip.strip()
        if request.client is not None:
            return request.client.host
        return "unknown"
