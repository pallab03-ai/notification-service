"""Create the push_notifications_test database if it does not exist."""

import asyncio
import asyncpg


async def main() -> None:
    conn = await asyncpg.connect(
        host="localhost", port=5432, user="postgres", password="root", database="postgres"
    )
    exists = await conn.fetchval(
        "SELECT 1 FROM pg_database WHERE datname = 'push_notifications_test'"
    )
    if not exists:
        await conn.execute("CREATE DATABASE push_notifications_test")
        print("Created database push_notifications_test")
    else:
        print("Database push_notifications_test already exists")
    await conn.close()


asyncio.run(main())
