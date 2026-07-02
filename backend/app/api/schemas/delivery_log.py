


from __future__ import annotations

from app.schemas.base import SchemaBase
from app.schemas.delivery_log import DeliveryLogRead
from pydantic import Field


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class DeliveryLogResponse(DeliveryLogRead):
    """Public representation of a delivery log."""


class DeliveryLogListResponse(SchemaBase):
    """Response of the list endpoints (``GET /delivery-logs``,
    ``GET /devices/{id}/delivery-logs``).

    Wraps the page of logs plus a ``count`` so the client
    doesn't have to count on the wire.
    """

    delivery_logs: list[DeliveryLogResponse] = Field(
        ..., description="Delivery logs (current page)."
    )
    count: int = Field(
        ..., description="Number of logs in the current page."
    )


class NotificationDeliveryLogResponse(SchemaBase):
    """Response of ``GET /notifications/{id}/delivery-logs``.

    Same shape as :class:`DeliveryLogListResponse` plus the
    ``notification_id`` so the OpenAPI consumer can
    confirm the scope of the returned logs.
    """

    notification_id: str = Field(
        ..., description="The notification whose logs are listed."
    )
    delivery_logs: list[DeliveryLogResponse] = Field(
        ..., description="Delivery logs for the notification."
    )
    count: int = Field(
        ..., description="Number of logs in the current page."
    )
