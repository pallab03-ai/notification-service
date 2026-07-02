"""Notification Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import ConfigDict, Field

from app.models.notification import NotificationStatus, NotificationType, Priority
from app.schemas.base import SchemaBase


class NotificationCreate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    user_id: UUID = Field(..., description="Target user identifier.")
    title: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Headline shown to the user.",
    )
    body: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        description="Message body (4 KB upper bound).",
    )
    data_payload: dict[str, Any] | None = Field(
        default_factory=dict,
        description="Arbitrary client-side key/value data.",
    )
    notification_type: NotificationType = Field(..., description="Kind of notification.")
    priority: Priority = Field(..., description="Delivery priority.")
    scheduled_at: datetime | None = Field(
        default=None,
        description="When the notification should be delivered (UTC).",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="When the notification becomes invalid (UTC).",
    )


class NotificationRead(SchemaBase):
    """Public representation of a notification."""

    id: UUID = Field(..., description="Notification identifier.")
    user_id: UUID = Field(..., description="Target user identifier.")
    title: str = Field(..., description="Headline shown to the user.")
    body: str = Field(..., description="Message body.")
    data_payload: dict[str, Any] | None = Field(
        default=None,
        description="Client-side payload.",
    )
    notification_type: NotificationType = Field(..., description="Kind of notification.")
    priority: Priority = Field(..., description="Delivery priority.")
    status: NotificationStatus = Field(..., description="Lifecycle status.")
    scheduled_at: datetime | None = Field(
        default=None,
        description="Scheduled delivery time (UTC).",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="Expiration time (UTC).",
    )
    created_at: datetime = Field(..., description="Record creation timestamp (UTC).")
    updated_at: datetime = Field(..., description="Last-update timestamp (UTC).")


class NotificationUpdate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="New headline.",
    )
    body: str | None = Field(
        default=None,
        min_length=1,
        max_length=4096,
        description="New message body.",
    )
    data_payload: dict[str, Any] | None = Field(
        default=None,
        description="New client-side payload (use ``None`` to clear).",
    )
    priority: Priority | None = Field(default=None, description="New delivery priority.")
    scheduled_at: datetime | None = Field(
        default=None,
        description="New scheduled delivery time (UTC).",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="New expiration time (UTC).",
    )


class NotificationInDB(NotificationRead):
    """Internal representation.

    For notifications there is no secret to hide, so this
    shape mirrors :class:`NotificationRead`. The class exists
    to preserve the create / read / update / in-db symmetry
    that the other entity schemas use; a future module can
    add internal fields (e.g. a failure reason) without
    breaking the public contract.
    """


class NotificationStatusUpdate(SchemaBase):
    """Focused payload for the status-transition use case.

    Status transitions are server-driven: the worker flips a
    notification from PENDING to QUEUED, from QUEUED to
    PROCESSING, and so on. A dedicated single-field payload
    keeps the transition endpoint unambiguous and prevents
    accidental mutation of other fields.
    """

    model_config = ConfigDict(extra="forbid")

    status: NotificationStatus = Field(..., description="New lifecycle status.")
