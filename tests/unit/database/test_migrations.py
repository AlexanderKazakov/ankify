import asyncio

import asyncpg
import pytest

from ankify.database import open_database, read_migrations, run_missing_migrations


async def _tables(database: asyncpg.Pool) -> set[str]:
    rows = await database.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    )
    return {row["table_name"] for row in rows}


def test_migration_file_names_have_different_numbers_in_order():
    numbers = [int(file_name.split("_")[0]) for file_name in read_migrations()]

    assert numbers == list(range(1, len(numbers) + 1))


async def test_empty_database_gets_all_tables_and_keeps_data_after_a_restart(
    database_url,
):
    async with open_database(database_url) as database:
        assert {"app_users", "schema_migrations"} <= await _tables(database)
        await database.execute(
            "INSERT INTO app_users (sign_in_provider, provider_account_id, email) "
            "VALUES ('google', '1', 'a@example.com')"
        )

    async with open_database(database_url) as database:
        assert await database.fetchval("SELECT count(*) FROM app_users") == 1


async def test_only_the_new_migration_runs(database_url):
    old_version = {"0001_first.sql": "CREATE TABLE first (id int)"}
    new_version = {**old_version, "0002_second.sql": "CREATE TABLE second (id int)"}

    async with asyncpg.create_pool(database_url) as database:
        await run_missing_migrations(database, old_version)
        await database.execute("INSERT INTO first VALUES (1)")
        await run_missing_migrations(database, new_version)

        assert {"first", "second"} <= await _tables(database)
        assert await database.fetchval("SELECT count(*) FROM first") == 1


async def test_failed_migration_leaves_nothing_behind_and_can_run_again(database_url):
    broken = {"0001_first.sql": "CREATE TABLE first (id int); SELECT no_such_column"}
    repaired = {"0001_first.sql": "CREATE TABLE first (id int)"}

    async with asyncpg.create_pool(database_url) as database:
        with pytest.raises(asyncpg.UndefinedColumnError):
            await run_missing_migrations(database, broken)
        assert "first" not in await _tables(database)

        await run_missing_migrations(database, repaired)
        assert "first" in await _tables(database)


async def test_two_servers_can_start_at_the_same_time(database_url):
    migrations = {"0001_first.sql": "SELECT pg_sleep(0.1); CREATE TABLE first (id int)"}

    async with (
        asyncpg.create_pool(database_url) as one,
        asyncpg.create_pool(database_url) as two,
    ):
        await asyncio.gather(
            run_missing_migrations(one, migrations),
            run_missing_migrations(two, migrations),
        )

        assert await one.fetchval("SELECT count(*) FROM schema_migrations") == 1
