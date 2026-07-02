"""Structured error schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorDetail(BaseModel):


    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "code": "validation_error",
                "message": "value is not a valid email address",
                "field": "user.email",
            }
        }
    )

    code: str = Field(..., description="Stable machine-readable error code.")
    message: str = Field(..., description="Human-readable error message.")
    field: str | None = Field(default=None, description="Optional offending field path.")


class ErrorPayload(BaseModel):

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "errors": [
                    {
                        "code": "validation_error",
                        "message": "value is not a valid email address",
                        "field": "user.email",
                    }
                ]
            }
        }
    )

    errors: list[ErrorDetail] = Field(
        default_factory=list,
        description="List of structured error entries.",
    )


# ponytail: canonical error codes in one place, avoid stringly-typed mistakes.


class ErrorCode:
    """Stable error codes returned by the global exception handlers."""

    VALIDATION_ERROR: Literal["validation_error"] = "validation_error"
    HTTP_ERROR: Literal["http_error"] = "http_error"
    INTERNAL_ERROR: Literal["internal_error"] = "internal_error"
    NOT_FOUND: Literal["not_found"] = "not_found"
    METHOD_NOT_ALLOWED: Literal["method_not_allowed"] = "method_not_allowed"
    UNAUTHORIZED: Literal["unauthorized"] = "unauthorized"
    FORBIDDEN: Literal["forbidden"] = "forbidden"
    CONFLICT: Literal["conflict"] = "conflict"
    RATE_LIMITED: Literal["rate_limited"] = "rate_limited"
