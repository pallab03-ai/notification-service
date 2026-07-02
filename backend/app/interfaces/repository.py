"""Repository interface (Protocol)."""

from __future__ import annotations

from typing import Protocol, TypeVar, runtime_checkable

from app.models.base import ModelBase
from app.utils.types import ID

T = TypeVar("T", bound=ModelBase)


@runtime_checkable
class Repository(Protocol[T]):

    async def get(self, id: ID) -> T | None:
        """Return a single entity by its identifier, or ``None``."""
        ...

    async def get_by_id(self, id: ID) -> T | None:
        """Alias for :meth:`get`; kept for repository naming symmetry."""
        ...

    async def list(self, *, skip: int = 0, limit: int = 100) -> list[T]:
        """Return a page of entities."""
        ...

    async def create(self, obj: T) -> T:
        """Persist a new entity and return the stored representation."""
        ...

    async def update(self, id: ID, obj: T) -> T:
        """Apply ``obj`` to the entity identified by ``id`` and return it."""
        ...

    async def delete(self, id: ID) -> bool:
        """Remove the entity identified by ``id``; ``True`` if it existed."""
        ...
