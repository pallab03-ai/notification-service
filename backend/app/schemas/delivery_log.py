"""DeliveryLog Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import ConfigDict, Field

from app.models.delivery_log import DeliveryStatus
from app.schemas.base import SchemaBase


class DeliveryLogCreate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    notification_id: UUID = Field(..., description="Owning notification identifier.")
    device_id: UUID = Field(..., description="Target device identifier.")
    status: DeliveryStatus = Field(
        default=DeliveryStatus.PENDING,
        description="Outcome of the attempt (server-managed; defaults to PENDING).",
    )
    retry_count: int = Field(
        default=0,
        ge=0,
        description="Attempt number (0 = first attempt).",
    )
    provider_message_id: str | None = Field(
        default=None,
        description="Provider message ID (populated on success).",
    )
    provider_name: str | None = Field(
        default=None,
        max_length=50,
        description="Push provider name (e.g. 'FCM', 'APNS', 'WEB_PUSH').",
    )
    error_code: str | None = Field(
        default=None,
        max_length=100,
        description="Provider error code (populated on failure).",
    )
    error_message: str | None = Field(
        default=None,
        description="Provider error message (populated on failure).",
    )
    attempted_at: datetime | None = Field(
        default=None,
        description="When the attempt was made (UTC).",
    )
    delivered_at: datetime | None = Field(
        default=None,
        description="When the device acknowledged the push (UTC).",
    )


class DeliveryLogRead(SchemaBase):
    """Public representation of a delivery log."""

    id: UUID = Field(..., description="Delivery log identifier.")
    notification_id: UUID = Field(..., description="Owning notification identifier.")
    device_id: UUID = Field(..., description="Target device identifier.")
    status: DeliveryStatus = Field(..., description="Outcome of the attempt.")
    retry_count: int = Field(..., description="Attempt number.")
    provider_message_id: str | None = Field(
        default=None,
        description="Provider message ID.",
    )
    provider_name: str | None = Field(
        default=None,
        description="Push provider name.",
    )
    error_code: str | None = Field(
        default=None,
        description="Provider error code.",
    )
    error_message: str | None = Field(
        default=None,
        description="Provider error message.",
    )
    attempted_at: datetime | None = Field(
        default=None,
        description="When the attempt was made (UTC).",
    )
    delivered_at: datetime | None = Field(
        default=None,
        description="When the device acknowledged the push (UTC).",
    )
    created_at: datetime = Field(..., description="Record creation timestamp (UTC).")
    updated_at: datetime = Field(..., description="Last-update timestamp (UTC).")


class DeliveryLogUpdate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    status: DeliveryStatus | None = Field(default=None, description="New outcome.")
    retry_count: int | None = Field(
        default=None,
        ge=0,
        description="New attempt number.",
    )
    provider_message_id: str | None = Field(
        default=None,
        description="New provider message ID.",
    )
    provider_name: str | None = Field(
        default=None,
        max_length=50,
        description="New push provider name.",
    )
    error_code: str | None = Field(
        default=None,
        max_length=100,
        description="New error code.",
    )
    error_message: str | None = Field(
        default=None,
        description="New error message.",
    )
    attempted_at: datetime | None = Field(
        default=None,
        description="New attempted-at time (UTC).",
    )
    delivered_at: datetime | None = Field(
        default=None,
        description="New delivered-at time (UTC).",
    )


class DeliveryLogInDB(DeliveryLogRead):
    """Internal representation.

    For delivery logs there is no secret to hide, so this
    shape mirrors :class:`DeliveryLogRead`. The class
    exists to preserve the create / read / update / in-db
    symmetry that the other entity schemas use; a future
    module can add internal fields without breaking the
    public contract.
    """


class DeliveryStatusUpdate(SchemaBase):
    """Focused payload for the status-transition use case.

    Status transitions are server-driven: the worker flips
    a log from PENDING to SENT, or from FAILED to
    RETRIED, etc. A dedicated single-field payload keeps
    the transition endpoint unambiguous and prevents
    accidental mutation of other fields.
    """

    model_config = ConfigDict(extra="forbid")

    status: DeliveryStatus = Field(..., description="New outcome.")
