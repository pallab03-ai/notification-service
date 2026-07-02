"""Database health probe (SELECT 1)."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.database.session import get_session_factory

logger = logging.getLogger("app.database.health")


async def check_database_health() -> bool:
    try:
        factory = get_session_factory()
    except Exception:
        logger.warning("Database health: session factory not initialised")
        return False

    try:
        async with factory() as session:
            await session.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database health: probe failed: %s", exc.__class__.__name__)
        return False
