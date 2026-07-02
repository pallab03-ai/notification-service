"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-07-02 00:00:00

Initial schema for the Push Notification System.

Tables
------

* users
    Authenticated users. UUID PK, unique email, hashed password,
    audit and soft-delete columns from the mixins.

* devices
    Registered push-notification endpoints. UUID PK, FK to users
    (CASCADE on delete), unique device_token, platform enum,
    optional device metadata, is_active, last_seen.

* notifications
    Push requests addressed to a single user. UUID PK, FK to users
    (CASCADE on delete), title / body, JSONB data_payload,
    three enum columns (type, priority, status), optional
    scheduled_at / expires_at.

* delivery_logs
    Per-attempt delivery records. UUID PK, two FKs (notification +
    device, both CASCADE on delete), status enum, retry_count,
    optional provider response fields.

Naming convention
-----------------

The naming convention is wired up in :mod:`alembic.env` and applies
to every constraint. This file uses the same names explicitly so
the file is self-documenting and so autogenerate sees zero diff.

No data
-------

This revision contains DDL only - no INSERT, no UPDATE, no ALTER
beyond the CREATE statements.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# ---------------------------------------------------------------------------
# Enum value sets (kept in sync with app.models.{device,notification,delivery_log})
# ---------------------------------------------------------------------------
_PLATFORM_VALUES = ("android", "ios", "web")
_NOTIFICATION_TYPE_VALUES = ("marketing", "transactional", "system", "custom")
_PRIORITY_VALUES = ("low", "normal", "high", "critical")
_NOTIFICATION_STATUS_VALUES = ("pending", "queued", "processing", "completed", "failed", "cancelled")
_DELIVERY_STATUS_VALUES = (
    "pending",
    "sent",
    "failed",
    "retried",
    "invalid_token",
    "timeout",
    "expired",
)


def upgrade() -> None:
    # =======================================================================
    # users
    # =======================================================================
    op.create_table(
        "users",
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("length(email) > 0", name="ck_users_email_present"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
    )

    # =======================================================================
    # devices
    # =======================================================================
    op.create_table(
        "devices",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("device_token", sa.String(length=512), nullable=False),
        sa.Column(
            "platform",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column("device_name", sa.String(length=255), nullable=True),
        sa.Column("device_model", sa.String(length=255), nullable=True),
        sa.Column("os_version", sa.String(length=64), nullable=True),
        sa.Column("app_version", sa.String(length=64), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_devices_user_id_users",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("device_token", name="uq_devices_device_token"),
        sa.CheckConstraint(
            "platform IN ("
            + ", ".join(f"'{v}'" for v in _PLATFORM_VALUES)
            + ")",
            name="ck_devices_platform",
        ),
        sa.CheckConstraint("length(device_token) > 0", name="ck_devices_device_token_present"),
        sa.PrimaryKeyConstraint("id", name="pk_devices"),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])
    op.create_index("ix_devices_platform", "devices", ["platform"])
    op.create_index("ix_devices_is_active", "devices", ["is_active"])

    # =======================================================================
    # notifications
    # =======================================================================
    op.create_table(
        "notifications",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("data_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "notification_type",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column(
            "priority",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_notifications_user_id_users",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "notification_type IN ("
            + ", ".join(f"'{v}'" for v in _NOTIFICATION_TYPE_VALUES)
            + ")",
            name="ck_notifications_notification_type",
        ),
        sa.CheckConstraint(
            "priority IN (" + ", ".join(f"'{v}'" for v in _PRIORITY_VALUES) + ")",
            name="ck_notifications_priority",
        ),
        sa.CheckConstraint(
            "status IN ("
            + ", ".join(f"'{v}'" for v in _NOTIFICATION_STATUS_VALUES)
            + ")",
            name="ck_notifications_status",
        ),
        sa.CheckConstraint("length(title) > 0", name="ck_notifications_title_present"),
        sa.CheckConstraint("length(body) > 0", name="ck_notifications_body_present"),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_status", "notifications", ["status"])
    op.create_index("ix_notifications_priority", "notifications", ["priority"])
    op.create_index("ix_notifications_scheduled_at", "notifications", ["scheduled_at"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])

    # =======================================================================
    # delivery_logs
    # =======================================================================
    op.create_table(
        "delivery_logs",
        sa.Column(
            "notification_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("provider_message_id", sa.Text(), nullable=True),
        sa.Column("provider_name", sa.String(length=50), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            name="fk_delivery_logs_notification_id_notifications",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name="fk_delivery_logs_device_id_devices",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{v}'" for v in _DELIVERY_STATUS_VALUES) + ")",
            name="ck_delivery_logs_status",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_delivery_logs_retry_count_nonneg"),
        sa.PrimaryKeyConstraint("id", name="pk_delivery_logs"),
    )
    op.create_index(
        "ix_delivery_logs_notification_id", "delivery_logs", ["notification_id"]
    )
    op.create_index("ix_delivery_logs_device_id", "delivery_logs", ["device_id"])
    op.create_index("ix_delivery_logs_status", "delivery_logs", ["status"])
    op.create_index("ix_delivery_logs_retry_count", "delivery_logs", ["retry_count"])
    op.create_index(
        "ix_delivery_logs_attempted_at", "delivery_logs", ["attempted_at"]
    )
    op.create_index("ix_delivery_logs_created_at", "delivery_logs", ["created_at"])


def downgrade() -> None:
    # Drop in reverse dependency order.
    op.drop_index("ix_delivery_logs_created_at", table_name="delivery_logs")
    op.drop_index("ix_delivery_logs_attempted_at", table_name="delivery_logs")
    op.drop_index("ix_delivery_logs_retry_count", table_name="delivery_logs")
    op.drop_index("ix_delivery_logs_status", table_name="delivery_logs")
    op.drop_index("ix_delivery_logs_device_id", table_name="delivery_logs")
    op.drop_index("ix_delivery_logs_notification_id", table_name="delivery_logs")
    op.drop_table("delivery_logs")

    op.drop_index("ix_notifications_created_at", table_name="notifications")
    op.drop_index("ix_notifications_scheduled_at", table_name="notifications")
    op.drop_index("ix_notifications_priority", table_name="notifications")
    op.drop_index("ix_notifications_status", table_name="notifications")
    op.drop_index("ix_notifications_user_id", table_name="notifications")
    op.drop_table("notifications")

    op.drop_index("ix_devices_is_active", table_name="devices")
    op.drop_index("ix_devices_platform", table_name="devices")
    op.drop_index("ix_devices_user_id", table_name="devices")
    op.drop_table("devices")

    op.drop_table("users")
