

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import ConfigDict, Field

from app.models.notification import NotificationType, Priority
from app.schemas.base import SchemaBase
from app.schemas.notification import NotificationRead


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class CreateNotificationRequest(SchemaBase):
    """Payload accepted by ``POST /notifications``.

    ``user_id`` is intentionally absent — the authenticated
    principal (resolved by :func:`get_current_user`) is the
    owner. Clients cannot create a notification on behalf of
    another user.

    ``status`` is server-managed and starts as PENDING; it
    is excluded from the create payload. ``notification_type``
    and ``priority`` are required at create time (no
    defaults).
    """

    model_config = ConfigDict(extra="forbid")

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
        default=None,
        description="Arbitrary client-side key/value data.",
    )
    notification_type: NotificationType = Field(
        ..., description="Kind of notification."
    )
    priority: Priority = Field(..., description="Delivery priority.")
    scheduled_at: datetime | None = Field(
        default=None,
        description="When the notification should be delivered (UTC).",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="When the notification becomes invalid (UTC).",
    )


class UpdateNotificationRequest(SchemaBase):
    """Payload accepted by ``PUT /notifications/{notification_id}``.

    Mutable metadata only. ``user_id``, ``notification_type``,
    and ``status`` are excluded — they are server-managed and
    have their own dedicated paths (status: ``PATCH /cancel``,
    ``PATCH /expire``; type: immutable by design).
    """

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
        description="New client-side payload (use ``null`` to clear).",
    )
    priority: Priority | None = Field(
        default=None, description="New delivery priority."
    )
    scheduled_at: datetime | None = Field(
        default=None,
        description="New scheduled delivery time (UTC).",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="New expiration time (UTC).",
    )


class CancelNotificationRequest(SchemaBase):
    """Payload accepted by ``PATCH /notifications/{id}/cancel``.

    Empty by design (the service takes no parameters besides
    the path id). A dedicated request model is defined so a
    future field (e.g. a cancellation reason) can be added
    without breaking the wire contract.
    """

    model_config = ConfigDict(extra="forbid")


class ExpireNotificationRequest(SchemaBase):
    """Payload accepted by ``PATCH /notifications/{id}/expire``.

    Same rationale as :class:`CancelNotificationRequest` —
    the service takes only the path id today, but the model
    is in place for a future reason / source field.
    """

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class NotificationResponse(NotificationRead):
    """Public representation of a notification."""


class CreateNotificationResponse(NotificationResponse):
    """Response of ``POST /notifications`` — the new notification.

    Same shape as :class:`NotificationResponse`; kept as a
    separate class so OpenAPI documents a stable
    ``CreateNotificationResponse`` title for the create
    endpoint.
    """


class NotificationListResponse(SchemaBase):
    """Response of ``GET /notifications``.

    Wraps the page of notifications plus a ``count`` so the
    client doesn't have to count on the wire. ``count`` is
    the number of notifications in the returned
    ``notifications`` list; the service does not paginate in
    this module (pagination / filtering / search are
    explicitly out of scope per the spec).
    """

    notifications: list[NotificationResponse] = Field(
        ..., description="Owned notifications (current page)."
    )
    count: int = Field(
        ..., description="Number of notifications in the current page."
    )
