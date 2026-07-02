

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.models.notification import Notification
from app.repositories.base import BaseRepository


class DeliveryLogRepository(BaseRepository[DeliveryLog]):
    """Async SQLAlchemy repository for the :class:`DeliveryLog` model."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, DeliveryLog)

    async def get_by_user(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:

        result = await self._session.execute(
            select(self.model)
            .join(Notification, self.model.notification_id == Notification.id)
            .where(Notification.user_id == user_id)
            .order_by(self.model.attempted_at.desc().nulls_last())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_notification(
        self,
        notification_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:

        result = await self._session.execute(
            select(self.model)
            .where(self.model.notification_id == notification_id)
            .order_by(self.model.attempted_at.asc().nulls_last())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_device(
        self,
        device_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:

        result = await self._session.execute(
            select(self.model)
            .where(self.model.device_id == device_id)
            .order_by(self.model.attempted_at.desc().nulls_last())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_failed(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[DeliveryLog]:

        failure_states = (
            DeliveryStatus.FAILED,
            DeliveryStatus.INVALID_TOKEN,
            DeliveryStatus.TIMEOUT,
            DeliveryStatus.EXPIRED,
        )
        result = await self._session.execute(
            select(self.model)
            .where(self.model.status.in_(failure_states))
            .order_by(self.model.attempted_at.desc().nulls_last())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def increment_retry(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:

        log = await self.get_by_id(delivery_log_id)
        if log is None:
            return None
        log.retry_count = log.retry_count + 1
        await self._session.flush()
        return log
