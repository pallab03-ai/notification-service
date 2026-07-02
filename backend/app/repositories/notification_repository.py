"""Notification repository.

Async SQLAlchemy repository for the :class:`Notification`
model. Provides the generic :class:`BaseRepository` CRUD
plus four notification-specific query helpers. No
sending, no worker logic — those concerns belong to the
queue and worker layers.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification, NotificationStatus
from app.repositories.base import BaseRepository


class NotificationRepository(BaseRepository[Notification]):
    """Async SQLAlchemy repository for the :class:`Notification` model."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Notification)

    async def get_by_user(
        self, user_id: uuid.UUID, *, skip: int = 0, limit: int = 100
    ) -> list[Notification]:
        """Return all notifications addressed to ``user_id``.

        Ordered by ``created_at`` descending so the most
        recent request comes first.
        """
        result = await self._session.execute(
            select(self.model)
            .where(self.model.user_id == user_id)
            .order_by(self.model.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_pending(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[Notification]:
        """Return notifications with ``status = PENDING``.

        Ordered by ``created_at`` ascending so the oldest
        pending request is processed first.
        """
        result = await self._session.execute(
            select(self.model)
            .where(self.model.status == NotificationStatus.PENDING)
            .order_by(self.model.created_at.asc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_scheduled(
        self,
        before: datetime | None = None,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        """Return notifications with a non-null ``scheduled_at`` <= ``before``.

        ``before`` defaults to ``datetime.now(timezone.utc)``
        so the worker can pull the next batch of due
        scheduled requests.
        """
        cutoff = before if before is not None else datetime.now(
            datetime.now().astimezone().tzinfo  # type: ignore[arg-type]
            or datetime.timezone.utc
        )
        result = await self._session.execute(
            select(self.model)
            .where(
                self.model.scheduled_at.isnot(None),
                self.model.scheduled_at <= cutoff,
            )
            .order_by(self.model.scheduled_at.asc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def update_status(
        self,
        notification_id: uuid.UUID,
        status: NotificationStatus,
    ) -> Notification | None:
        """Transition the notification identified by ``notification_id`` to ``status``.

        Returns the updated notification, or ``None`` if
        no notification matches ``notification_id``.
        Status-transition policy is enforced at the service
        layer; this method performs the storage change.
        """
        notification = await self.get_by_id(notification_id)
        if notification is None:
            return None
        notification.status = status
        await self._session.flush()
        return notification
