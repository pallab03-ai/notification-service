"""Service interface (Protocol)."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Service(Protocol):

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        """Run the service's primary operation."""
        ...
