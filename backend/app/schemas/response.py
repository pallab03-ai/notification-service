"""Standard API response envelope."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):


    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Operation completed.",
                "data": {"key": "value"},
                "timestamp": "2026-07-01T12:00:00.000000+00:00",
            }
        }
    )

    success: bool = Field(..., description="Whether the operation succeeded.")
    message: str = Field(..., description="Human-readable outcome message.")
    data: T | None = Field(default=None, description="Response payload.")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Server-side UTC timestamp at which the response was produced.",
    )

    def model_dump_json(self, **kwargs: Any) -> str:  # pragma: no cover - passthrough
        return super().model_dump_json(**kwargs)
