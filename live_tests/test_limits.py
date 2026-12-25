"""The usage limits, as an AI client and the Chrome extension see them."""

import json
import uuid

import pytest
from fastmcp.exceptions import ToolError

from ankify.mcp.extension_upload import MAX_UPLOAD_BYTES

from .accounts import OWNER, SECOND, THIRD
from .conftest import NOTES_PER_APP_USER_PER_DAY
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


async def test_largest_upload_of_the_extension_arrives_and_a_larger_one_is_refused(
    live_server, mcp_client_of
):
    """Caddy and the server have each a limit for the size of a request. An upload
    of the Chrome extension with the largest allowed size must pass both."""
    file = {
        "schema": 1,
        "written_at": "2026-12-25T12:00:00.000Z",
        "text_count": 1,
        "texts": [{"text": "der Elefant", "added_at": "2026-12-25T12:00:00.000Z"}],
    }
    largest = json.dumps(file).encode().ljust(MAX_UPLOAD_BYTES)
    # The address of a browser that no other test uses.
    address = f"{live_server.url}/extension-input/{uuid.uuid4()}"

    async with mcp_client_of(THIRD) as client, live_server.http_client() as http:
        # The extension signs in like an MCP client, so the sign-in of this client
        # works for an upload too.
        sign_in = client.transport.auth
        arrived = await http.put(f"{address}/text-input", content=largest, auth=sign_in)
        new_input = await client.call_tool("get_new_input_from_Chrome_extension", {})
        too_large = await http.put(
            f"{address}/text-input", content=largest + b" ", auth=sign_in
        )
        deleted = await http.delete(address, auth=sign_in)

    assert arrived.status_code == 204
    assert "der Elefant" in new_input.data
    assert too_large.status_code == 413
    assert deleted.status_code == 204
