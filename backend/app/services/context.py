"""Request-scoped data carried across the service layer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ServiceContext(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
    )

    request_id: UUID | None = None
    user_id: UUID | None = None
    correlation_id: UUID | None = None
    trace_id: UUID | None = None
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    def with_user(self, user_id: UUID) -> ServiceContext:
        return self.model_copy(update={"user_id": user_id})

    def merge_metadata(self, **values: Any) -> None:
        merged = {**self.metadata, **values}
        self.metadata = merged
