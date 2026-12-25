"""The usage limits, as an AI client sees them."""

import pytest
from fastmcp.exceptions import ToolError

from .conftest import NOTES_PER_APP_USER_PER_DAY, OWNER, SECOND
from .decks import convert, tsv_of


async def test_ai_client_reads_the_limits_in_the_tool_description(mcp_client_of):
    async with mcp_client_of(OWNER) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}

    description = tools["convert_TSV_to_Anki_deck"].description
    assert "at most 100 characters per note side" in description
    assert "at most 100 notes per deck" in description


async def test_deck_that_is_too_large_is_refused_with_advice(mcp_client_of):
    async with mcp_client_of(OWNER) as client:
        with pytest.raises(ToolError, match="limit is 100 notes per deck. Split"):
            await convert(client, tsv_of(101))
        with pytest.raises(ToolError, match="limit is 100 characters per note side"):
            await convert(client, f"{'x' * 101}\tWort\tEnglish\tGerman")


async def test_app_user_reaches_the_limit_of_notes_per_day(real_speech, mcp_client_of):
    async with mcp_client_of(SECOND) as client:
        await convert(client, tsv_of(1))

        with pytest.raises(ToolError) as error:
            await convert(client, tsv_of(NOTES_PER_APP_USER_PER_DAY))

    assert (
        f"The deck has {NOTES_PER_APP_USER_PER_DAY} notes, and "
        f"{NOTES_PER_APP_USER_PER_DAY - 1} notes are left for this user today"
    ) in str(error.value)


async def test_internal_error_text_stays_on_the_server(mcp_client_of, live_server):
    """Klingon is no language of the server. The AI client gets the name of the wrong
    language, and nothing else from inside the server."""
    async with mcp_client_of(OWNER) as client:
        with pytest.raises(ToolError) as error:
            await convert(client, "word\tWort\tEnglish\tKlingon")

    assert "klingon" in str(error.value).lower()
    assert "Traceback" not in str(error.value)
