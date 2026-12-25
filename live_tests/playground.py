"""The public server on this computer, to try it by hand. No Google account is needed.

    docker compose -f deployment/development/compose.yaml up -d --wait
    uv run python -m live_tests.playground

The sign-in goes to the stand-in Google. Its page shows the test accounts, and a click
signs one in. The decks get real speech from Azure, with the key from the file .env.
The sign-ins and the input of the Chrome extension stay in the database
`ankify_playground` until the next start. Ctrl+C stops everything.
"""

import argparse
import asyncio
import os
from urllib.parse import urlsplit, urlunsplit

import asyncpg
from dotenv import load_dotenv

from ankify.mcp import ankify_public_server
from tests.database_fixture import DEVELOPMENT_SERVER_URL

from .live_server import PROJECT_DIRECTORY
from .server_with_stand_in_google import google_sign_in_at
from .stand_in_google import StandInAccount, StandInGoogle

DATABASE_NAME = "ankify_playground"
ALLOWED_ACCOUNT = "owner@example.com"
REFUSED_ACCOUNT = "stranger@example.com"
GOOGLE_CLIENT_ID = "playground-client-id"
GOOGLE_CLIENT_SECRET = "playground-client-secret"


async def _playground_database_url() -> str:
    """Creates the database at the first start."""
    try:
        server = await asyncpg.connect(DEVELOPMENT_SERVER_URL, timeout=5)
    except (OSError, TimeoutError, asyncpg.PostgresError) as e:
        raise SystemExit(
            "No Postgres. Start it with `docker compose -f "
            f"deployment/development/compose.yaml up -d --wait`. Error: {e}"
        ) from None
    try:
        exists = await server.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", DATABASE_NAME
        )
        if not exists:
            await server.execute(f"CREATE DATABASE {DATABASE_NAME}")
    finally:
        await server.close()
    return urlunsplit(
        urlsplit(DEVELOPMENT_SERVER_URL)._replace(path=f"/{DATABASE_NAME}")
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="The public Ankify server on this computer, to try it by hand."
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--stand-in-google-port", type=int, default=8001)
    arguments = parser.parse_args()

    load_dotenv()
    server_url = f"http://localhost:{arguments.port}"
    settings = {
        "PUBLIC_SERVER__URL": server_url,
        "PUBLIC_SERVER__LISTEN_PORT": str(arguments.port),
        "PUBLIC_SERVER__DECKS_DIRECTORY": str(
            PROJECT_DIRECTORY / "live_tests" / "playground_data" / "decks"
        ),
        "DATABASE__URL": asyncio.run(_playground_database_url()),
        "SIGN_IN__GOOGLE_CLIENT_ID": GOOGLE_CLIENT_ID,
        "SIGN_IN__GOOGLE_CLIENT_SECRET": GOOGLE_CLIENT_SECRET,
        "SIGN_IN__ALLOWED_EMAILS": ALLOWED_ACCOUNT,
    }
    for name, value in settings.items():
        os.environ[f"ANKIFY__{name}"] = value
    has_azure_key = bool(os.environ.get("ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY"))
    if not has_azure_key:
        # Without a key the server does not start.
        os.environ["ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY"] = "no-azure-key"

    stand_in_google = StandInGoogle(
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        redirect_uri=f"{server_url}/auth/callback",
        accounts=[
            StandInAccount(ALLOWED_ACCOUNT, "stand-in-account-1"),
            StandInAccount(REFUSED_ACCOUNT, "stand-in-account-2"),
        ],
    )
    with stand_in_google.running(arguments.stand_in_google_port) as stand_in_url:
        print(
            f"\nPublic server:    {server_url}/mcp\n"
            f"Stand-in Google:  {stand_in_url}\n"
            f"  {ALLOWED_ACCOUNT} may use the server, {REFUSED_ACCOUNT} is refused.\n"
            "Claude Code:      claude mcp add --transport http ankify-playground "
            f"{server_url}/mcp\n"
            f"Chrome extension: enter {server_url} under `Use a public server`.\n"
            + (
                ""
                if has_azure_key
                else "No Azure key in .env: the sign-in works, the decks fail.\n"
            ),
            flush=True,
        )
        ankify_public_server.GoogleSignIn = google_sign_in_at(stand_in_url)
        ankify_public_server.main()


if __name__ == "__main__":
    main()
