"""Engine and session-factory lifecycle."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.database.config import DatabaseSettings
from app.database.engine import create_engine, create_session_factory

_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def get_engine(settings: DatabaseSettings | None = None) -> AsyncEngine:
    
    global _engine
    if _engine is None:
        _engine = create_engine(settings)
    return _engine


def set_engine(engine: AsyncEngine | None) -> None:
   
    global _engine, _session_factory
    _engine = engine
    _session_factory = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
   
    global _session_factory
    if _session_factory is None:
        _session_factory = create_session_factory(get_engine())
    return _session_factory


def set_session_factory(
    factory: async_sessionmaker[AsyncSession] | None,
) -> None:
   
    global _session_factory
    _session_factory = factory


async def dispose_engine() -> None:
  
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
