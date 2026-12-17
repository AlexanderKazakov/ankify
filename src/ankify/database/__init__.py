"""The Postgres database of the public server. The local server has no database."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources

import asyncpg

from ..logging import get_logger

# Any number works, if all versions of the server use the same one.
_TABLE_CHANGES_LOCK_ID = 4_711_001

logger = get_logger("ankify.database")


@asynccontextmanager
async def open_database(url: str) -> AsyncIterator[asyncpg.Pool]:
    """Connects to the database and brings its tables to the state of this version."""
    async with asyncpg.create_pool(url, min_size=1, max_size=10) as database:
        await run_missing_migrations(database, read_migrations())
        yield database


def read_migrations() -> dict[str, str]:
    """The SQL files that change the tables, in their order: file name -> SQL text."""
    files = [
        file
        for file in resources.files("ankify.database.migrations").iterdir()
        if file.name.endswith(".sql")
    ]
    return {
        file.name: file.read_text(encoding="utf-8")
        for file in sorted(files, key=lambda file: file.name)
    }


async def run_missing_migrations(
    database: asyncpg.Pool, migrations: dict[str, str]
) -> None:
    """Runs the migrations that the table schema_migrations does not list yet."""
    async with database.acquire() as connection:
        # A second server that starts at the same time waits here.
        await connection.execute("SELECT pg_advisory_lock($1)", _TABLE_CHANGES_LOCK_ID)
        try:
            await connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    file_name text PRIMARY KEY,
                    finished_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            finished = {
                row["file_name"]
                for row in await connection.fetch(
                    "SELECT file_name FROM schema_migrations"
                )
            }
            for file_name, sql in migrations.items():
                if file_name in finished:
                    continue
                logger.info("Running the database migration %s", file_name)
                # One transaction: after an error nothing of this file stays.
                async with connection.transaction():
                    await connection.execute(sql)
                    await connection.execute(
                        "INSERT INTO schema_migrations (file_name) VALUES ($1)",
                        file_name,
                    )
        finally:
            await connection.execute(
                "SELECT pg_advisory_unlock($1)", _TABLE_CHANGES_LOCK_ID
            )
