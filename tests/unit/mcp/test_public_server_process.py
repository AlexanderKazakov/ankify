"""Tests that need the public server as it runs in production, with signals."""

import asyncio
import os
import signal

import httpx
import pytest

from ankify.mcp import ankify_public_server
from ankify.mcp.ankify_public_server import run_public_server

from ..tts.fake_tts import FakeTTSClient, use_fake_tts_client
from .public_server_for_tests import (
    SignInForTests,
    free_port,
    mcp_client,
    public_server_settings,
)


@pytest.fixture
async def server(monkeypatch, tmp_path, database_url):
    """Gives the local address and the task of `run_public_server`."""
    port = free_port()
    settings = public_server_settings(
        monkeypatch,
        tmp_path,
        DATABASE__URL=database_url,
        PUBLIC_SERVER__LISTEN_PORT=str(port),
    )
    monkeypatch.setattr(
        ankify_public_server,
        "GoogleSignIn",
        lambda sign_in_settings, url, database: SignInForTests(database),
    )
    address = f"http://127.0.0.1:{port}"
    # uvicorn sends the signal again after its end. Here it must not stop pytest.
    previous_handler = signal.signal(signal.SIGTERM, lambda *arguments: None)
    task = asyncio.create_task(run_public_server(settings))
    async with httpx.AsyncClient() as client:
        while True:
            assert not task.done()
            try:
                await client.get(f"{address}/health")
                break
            except httpx.ConnectError:
                await asyncio.sleep(0.05)
    try:
        yield address, task
    finally:
        if not task.done():
            os.kill(os.getpid(), signal.SIGTERM)
        await task
        signal.signal(signal.SIGTERM, previous_handler)


async def test_open_deck_is_finished_before_the_server_stops(server, monkeypatch):
    address, task = server
    tts_client = FakeTTSClient(seconds_per_request=2)
    use_fake_tts_client(monkeypatch, tts_client)

    async with mcp_client(address) as client:
        # FastMCP's client needs the tool list after a call, and then the server is gone.
        await client.list_tools()
        deck = asyncio.create_task(
            client.call_tool(
                "convert_TSV_to_Anki_deck",
                {
                    "tsv_vocabulary": "word\tWort\tEnglish\tGerman",
                    "note_type": "basic",
                    "deck_name": "Deck",
                },
            )
        )
        while not tts_client.requested:
            await asyncio.sleep(0.01)
        os.kill(os.getpid(), signal.SIGTERM)
        result = await asyncio.wait_for(deck, timeout=10)

    assert "/decks/Deck-" in result.data
    await asyncio.wait_for(task, timeout=10)


async def test_redirect_keeps_https_behind_caddy(server):
    address, _ = server
    async with httpx.AsyncClient() as client:
        redirect = await client.post(
            f"{address}/mcp/",
            headers={"Host": "mcp.ankify.test", "X-Forwarded-Proto": "https"},
        )

    assert redirect.headers["Location"] == "https://mcp.ankify.test/mcp"
