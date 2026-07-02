"""Response factory helpers."""

from __future__ import annotations

from typing import Any

from app.schemas.response import APIResponse


def success_response(
    data: Any = None,
    message: str = "Operation completed.",
) -> APIResponse[Any]:
    return APIResponse[Any](success=True, message=message, data=data)


def failure_response(
    data: Any = None,
    message: str = "Operation failed.",
) -> APIResponse[Any]:
    return APIResponse[Any](success=False, message=message, data=data)


def created_response(
    data: Any = None,
    message: str = "Resource created.",
) -> APIResponse[Any]:
    return APIResponse[Any](success=True, message=message, data=data)
