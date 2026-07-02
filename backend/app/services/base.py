"""Abstract base for services."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager
from typing import Any, Generic, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.interfaces.service import Service
from app.repositories.base import BaseRepository
from app.services.context import ServiceContext

T = TypeVar("T")


class _ServiceNotBoundError(RuntimeError):
    pass


class BaseService(Service, ABC, Generic[T]):

    def __init__(
        self,
        repository: BaseRepository[T] | None = None,
        *,
        session: AsyncSession | None = None,
        context: ServiceContext | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._context = context
        self._logger = logging.getLogger(
            f"{self.__class__.__module__}.{self.__class__.__name__}"
        )

    @property
    def repository(self) -> BaseRepository[T] | None:
        return self._repository

    @property
    def session(self) -> AsyncSession | None:
        return self._session

    @property
    def context(self) -> ServiceContext | None:
        return self._context

    @property
    def logger(self) -> logging.Logger:
        return self._logger

    def _require_session(self) -> AsyncSession:
        if self._session is None:
            raise _ServiceNotBoundError(
                f"{type(self).__name__} has no AsyncSession; "
                "pass one via the DI provider (e.g. get_user_service)"
            )
        return self._session

    def begin(self) -> AbstractAsyncContextManager[Any]:
        return self._require_session().begin()

    async def flush(self) -> None:
        await self._require_session().flush()

    async def refresh(self, instance: Any) -> None:
        await self._require_session().refresh(instance)

    async def rollback(self) -> None:
        await self._require_session().rollback()

    @abstractmethod
    async def execute(self, *args: Any, **kwargs: Any) -> Any:  
        raise NotImplementedError
