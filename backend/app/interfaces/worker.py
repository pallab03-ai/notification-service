"""Worker interface (Protocol)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Worker(Protocol):

    async def run(self) -> None:
        """Start the worker's main loop."""
        ...

    async def stop(self) -> None:
        """Request a graceful shutdown of the worker."""
        ...

    async def health(self) -> bool:
        """Return ``True`` if the worker is healthy."""
        ...
