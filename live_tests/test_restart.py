"""A deployment stops the server and starts a new one. The app users notice nothing."""

import asyncio

import httpx

from .conftest import OWNER
from .decks import convert, tsv_of


async def test_connected_mcp_client_works_after_a_restart(live_server, mcp_client_of):
    async with mcp_client_of(OWNER) as client:
        before = await client.list_tools()

        await asyncio.to_thread(live_server.restart)

        after = await client.list_tools()
        skill = await client.call_tool("read_vocabulary_builder_skill", {})

    assert [tool.name for tool in after] == [tool.name for tool in before]
    assert "# Anki Vocabulary Builder" in skill.content[0].text


async def test_deck_link_works_after_a_restart(real_speech, live_server, mcp_client_of):
    async with mcp_client_of(OWNER) as client:
        link = await convert(client, tsv_of(1))

    await asyncio.to_thread(live_server.restart)

    async with httpx.AsyncClient() as http:
        download = await http.get(link)
    assert download.status_code == 200
    assert len(download.content) > 2_000
