"""Abstract base for ORM models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any


class ModelBase(ABC):
    """Abstract base for every ORM model in the system."""

    @property
    @abstractmethod
    def id(self) -> Any:
        """Return the model's primary key value."""
        ...

    @property
    @abstractmethod
    def created_at(self) -> datetime:
        """Return the creation timestamp (timezone-aware)."""
        ...

    @property
    @abstractmethod
    def updated_at(self) -> datetime:
        """Return the last-update timestamp (timezone-aware)."""
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} id={getattr(self, 'id', None)!r}>"
