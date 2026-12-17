"""A new, empty Postgres database for each test."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import asyncpg
import pytest

# The database of deployment/development/compose.yaml.
_DEVELOPMENT_SERVER_URL = (
    "postgresql://ankify:ankify-development@127.0.0.1:5439/postgres"
)
# Read once at import: some tests remove all ANKIFY__ variables.
_CONFIGURED_SERVER_URL = os.environ.get("ANKIFY__TEST__POSTGRES_URL")


@asynccontextmanager
async def new_test_database() -> AsyncIterator[str]:
    """Gives the URL of a new database. Deletes the database afterwards."""
    server_url = _CONFIGURED_SERVER_URL or _DEVELOPMENT_SERVER_URL
    try:
        server = await asyncpg.connect(server_url, timeout=5)
    except (OSError, TimeoutError, asyncpg.PostgresError) as e:
        # GitHub Actions sets the variable, so there a missing database is an error.
        if _CONFIGURED_SERVER_URL:
            raise
        pytest.skip(
            "No Postgres for the tests. Start it with `docker compose -f "
            f"deployment/development/compose.yaml up -d --wait`. Error: {e}"
        )
    name = f"ankify_test_{uuid4().hex}"
    try:
        await server.execute(f"CREATE DATABASE {name}")
        yield urlunsplit(urlsplit(server_url)._replace(path=f"/{name}"))
    finally:
        await server.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        await server.close()
