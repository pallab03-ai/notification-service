"""FastAPI dependency yielding an AsyncSession (commit on success, rollback on error, close in finally)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session_factory


async def get_db() -> AsyncIterator[AsyncSession]:
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    else:
        await session.commit()
    finally:
        await session.close()
