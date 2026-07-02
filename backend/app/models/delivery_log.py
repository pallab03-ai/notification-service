"""DeliveryLog ORM model and the DeliveryStatus enum."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.mixins import SoftDeleteMixin, TimestampMixin, UUIDMixin


class DeliveryStatus(enum.StrEnum):


    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    RETRIED = "retried"
    INVALID_TOKEN = "invalid_token"
    TIMEOUT = "timeout"
    EXPIRED = "expired"


class DeliveryLog(Base, UUIDMixin, TimestampMixin, SoftDeleteMixin):


    __tablename__ = "delivery_logs"
    __table_args__ = (
        Index("ix_delivery_logs_notification_id", "notification_id"),
        Index("ix_delivery_logs_device_id", "device_id"),
        Index("ix_delivery_logs_status", "status"),
        Index("ix_delivery_logs_retry_count", "retry_count"),
        Index("ix_delivery_logs_attempted_at", "attempted_at"),
        Index("ix_delivery_logs_created_at", "created_at"),
    )

    notification_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("notifications.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[DeliveryStatus] = mapped_column(
        SAEnum(
            DeliveryStatus,
            name="delivery_status",
            native_enum=False,
            length=20,
            create_constraint=False,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=DeliveryStatus.PENDING,
    )
    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    provider_message_id: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
    )
    provider_name: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
    )
    error_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        default=None,
    )
    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
    )
    attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
