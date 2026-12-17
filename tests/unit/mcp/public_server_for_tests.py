"""Runs the public server in tests: settings, sign-in without Google, a real port."""

import asyncio
import os
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import asyncpg
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.auth import AccessToken, AuthProvider, TokenVerifier

from ankify.app_users import AppUsers
from ankify.mcp.ankify_public_server import create_http_app
from ankify.mcp.public_server_settings import (
    PublicServerSettings,
    read_public_server_settings,
)
from ankify.mcp.sign_in import with_app_user_id

PUBLIC_URL = "https://mcp.ankify.test"
OWNER_EMAIL = "owner@example.com"


def public_server_settings(
    monkeypatch: pytest.MonkeyPatch, decks_directory: Path, **changed: str
) -> PublicServerSettings:
    """`changed` replaces or adds settings, for example TTS__MAX_PARALLEL_REQUESTS."""
    for name in list(os.environ):
        if name.startswith("ANKIFY__"):
            monkeypatch.delenv(name)
    values = {
        "PROVIDERS__AZURE__SUBSCRIPTION_KEY": "test-key",
        "PUBLIC_SERVER__URL": PUBLIC_URL,
        "PUBLIC_SERVER__DECKS_DIRECTORY": str(decks_directory),
        "DATABASE__URL": "postgresql://unused",
        "SIGN_IN__GOOGLE_CLIENT_ID": "test-client-id",
        "SIGN_IN__GOOGLE_CLIENT_SECRET": "test-client-secret",
        "SIGN_IN__ALLOWED_EMAILS": f"{OWNER_EMAIL}, second@example.com",
        **changed,
    }
    for name, value in values.items():
        monkeypatch.setenv(f"ANKIFY__{name}", value)
    return read_public_server_settings()


class SignInForTests(TokenVerifier):
    """The token `token-of-<name>` belongs to the app user <name>."""

    def __init__(self, database: asyncpg.Pool) -> None:
        super().__init__()
        self._app_users = AppUsers(database)

    async def app_user_id(self, name: str) -> UUID:
        return await self._app_users.find_or_create(
            sign_in_provider="test",
            provider_account_id=name,
            email=f"{name}@example.com",
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token.startswith("token-of-"):
            return None
        name = token.removeprefix("token-of-")
        return with_app_user_id(
            AccessToken(token=token, client_id=name, scopes=[], claims={}),
            await self.app_user_id(name),
        )


def free_port() -> int:
    with socket.socket() as free_socket:
        free_socket.bind(("127.0.0.1", 0))
        return free_socket.getsockname()[1]


@asynccontextmanager
async def running_public_server(
    settings: PublicServerSettings,
    database: asyncpg.Pool,
    sign_in: AuthProvider | None = None,
    port: int | None = None,
) -> AsyncIterator[str]:
    """Gives the local address of the running server."""
    port = port or free_port()
    app = create_http_app(settings, database, sign_in or SignInForTests(database))
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        assert not task.done()
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


def mcp_client(address: str, app_user: str = "owner") -> Client:
    return Client(
        StreamableHttpTransport(f"{address}/mcp", auth=f"token-of-{app_user}")
    )
