

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.device import Device
from app.repositories.base import BaseRepository


class DeviceRepository(BaseRepository[Device]):


    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Device)

    async def get_by_token(self, token: str) -> Device | None:

        result = await self._session.execute(
            select(self.model).where(self.model.device_token == token)
        )
        return result.scalar_one_or_none()

    async def get_by_user(
        self, user_id: uuid.UUID, *, skip: int = 0, limit: int = 100
    ) -> list[Device]:

        result = await self._session.execute(
            select(self.model)
            .where(self.model.user_id == user_id)
            .order_by(self.model.id)
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_active(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[Device]:

        result = await self._session.execute(
            select(self.model)
            .where(self.model.is_active.is_(True))
            .order_by(self.model.id)
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def update_last_seen(
        self, device_id: uuid.UUID, when: datetime
    ) -> Device | None:

        device = await self.get_by_id(device_id)
        if device is None:
            return None
        device.last_seen = when
        await self._session.flush()
        return device
