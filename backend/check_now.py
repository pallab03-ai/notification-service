import asyncio
from app.database.session import get_session_factory
from sqlalchemy import text

async def main():
    factory = get_session_factory()
    async with factory() as s:
        r = await s.execute(text(
            "select email from users where id = '1ceee105-fce7-4ca2-85c1-6fa458e154c8'"
        ))
        row = r.fetchone()
        print(f"Device owner: {row[0]}")

asyncio.run(main())
