

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from sqlalchemy import delete as sa_delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import ModelBase
from app.utils.types import ID

T = TypeVar("T", bound=ModelBase)


class BaseRepository(Generic[T]):

    model: type[T]

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        self._session = session
        self.model = model

    # Read

    async def get(self, id: ID) -> T | None:

        return await self.get_by_id(id)

    async def get_by_id(self, id: ID) -> T | None:

        result = await self._session.execute(
            select(self.model).where(self.model.id == id)  # type: ignore[attr-defined]
        )
        return result.scalar_one_or_none()

    async def get_all(self, *, skip: int = 0, limit: int = 100) -> list[T]:

        return await self.list(skip=skip, limit=limit)

    async def list(self, *, skip: int = 0, limit: int = 100) -> list[T]:

        result = await self._session.execute(
            select(self.model)
            .order_by(self.model.id)  # type: ignore[attr-defined]
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def filter_by(self, **kwargs: Any) -> list[T]:

        result = await self._session.execute(
            select(self.model).filter_by(**kwargs)
        )
        return list(result.scalars().all())

    async def exists(self, id: ID) -> bool:

        result = await self._session.execute(
            select(func.count())
            .select_from(self.model)
            .where(self.model.id == id)  # type: ignore[attr-defined]
        )
        return result.scalar_one() > 0

    async def count(self) -> int:

        result = await self._session.execute(
            select(func.count()).select_from(self.model)
        )
        return result.scalar_one()

    async def paginate(
        self, *, skip: int = 0, limit: int = 100
    ) -> tuple[list[T], int]:

        items = await self.get_all(skip=skip, limit=limit)
        total = await self.count()
        return items, total

    # Write

    async def create(self, obj: T) -> T:

        self._session.add(obj)
        await self._session.flush()
        return obj

    async def update(self, id: ID, obj: T) -> T | None:

        existing = await self.get_by_id(id)
        if existing is None:
            return None
        for column in self.model.__table__.columns:
            if column.name in ("id", "created_at"):
                continue
            setattr(existing, column.name, getattr(obj, column.name))
        await self._session.flush()
        return existing

    async def delete(self, id: ID) -> bool:

        result = await self._session.execute(
            sa_delete(self.model).where(
                self.model.id == id  # type: ignore[attr-defined]
            )
        )
        await self._session.flush()
        return bool(result.rowcount)

    async def soft_delete(self, id: ID) -> T | None:

        existing = await self.get_by_id(id)
        if existing is None:
            return None
        if not hasattr(existing, "is_deleted"):
            raise AttributeError(
                f"{self.model.__name__} does not support soft delete "
                "(missing SoftDeleteMixin)"
            )
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        await self._session.flush()
        return existing
