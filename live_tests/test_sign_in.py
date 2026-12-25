"""A real MCP client signs in through a real browser."""

import asyncio

import pytest
from key_value.aio.stores.memory import MemoryStore

from .accounts import OWNER, STRANGER, UNCONFIRMED
from .mcp_client import SignInThroughBrowser, mcp_client

PUBLIC_SERVER_TOOLS = {
    "convert_TSV_to_Anki_deck",
    "get_new_input_from_Chrome_extension",
    "read_vocabulary_builder_skill",
}


def new_sign_in(browser_context, account, stand_in_google_url) -> SignInThroughBrowser:
    """A sign-in that no other test has used."""
    return SignInThroughBrowser(
        browser_context, account, stand_in_google_url, token_storage=MemoryStore()
    )


async def test_mcp_client_signs_in_and_lists_the_tools(
    live_server, browser_context, stand_in_google_url
):
    sign_in = new_sign_in(browser_context, OWNER, stand_in_google_url)

    async with mcp_client(live_server, sign_in) as client:
        tools = await client.list_tools()

    assert {tool.name for tool in tools} == PUBLIC_SERVER_TOOLS
    assert sign_in.sign_ins_in_browser == 1


async def test_second_client_with_the_kept_sign_in_needs_no_browser(
    live_server, browser_context, stand_in_google_url
):
    token_storage = MemoryStore()
    first = SignInThroughBrowser(
        browser_context, OWNER, stand_in_google_url, token_storage
    )
    async with mcp_client(live_server, first) as client:
        await client.list_tools()

    second = SignInThroughBrowser(
        browser_context, OWNER, stand_in_google_url, token_storage
    )
    async with mcp_client(live_server, second) as client:
        tools = await client.list_tools()

    assert {tool.name for tool in tools} == PUBLIC_SERVER_TOOLS
    assert second.sign_ins_in_browser == 0


async def test_request_without_sign_in_is_refused_and_says_where_to_sign_in(
    live_server,
):
    async with live_server.http_client() as http:
        response = await http.post(
            f"{live_server.url}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert response.status_code == 401
        # An MCP client finds the sign-in server through this address.
        metadata_url = f"{live_server.url}/.well-known/oauth-protected-resource/mcp"
        assert metadata_url in response.headers["WWW-Authenticate"]
        metadata = (await http.get(metadata_url)).json()

    assert metadata["resource"] == f"{live_server.url}/mcp"
    assert metadata["authorization_servers"] == [f"{live_server.url}/"]


@pytest.mark.parametrize("account", [STRANGER, UNCONFIRMED])
async def test_account_that_may_not_use_the_server_is_refused(
    live_server, browser_context, stand_in_google_url, account
):
    sign_in = new_sign_in(browser_context, account, stand_in_google_url)

    with pytest.raises(Exception) as error:
        async with mcp_client(live_server, sign_in) as client:
            await client.list_tools()

    assert "401" in str(error.value)
    # The sign-in itself works. The server refuses the account afterwards.
    assert sign_in.sign_ins_in_browser >= 1
    assert "Refused an account that is not on the list" in live_server.log_text()


async def test_mcp_client_keeps_working_after_the_end_of_its_access_token(
    live_server,
    browser_context,
    stand_in_google,
    stand_in_google_url,
    access_tokens_for_2_seconds,
):
    """The MCP client and the server must get new tokens with their refresh tokens."""
    refreshed_before = stand_in_google.refreshed_access_tokens()
    sign_in = new_sign_in(browser_context, OWNER, stand_in_google_url)

    async with mcp_client(live_server, sign_in) as client:
        await client.list_tools()
        for _ in range(2):
            await asyncio.sleep(3)
            tools = await client.list_tools()

    assert {tool.name for tool in tools} == PUBLIC_SERVER_TOOLS
    assert sign_in.sign_ins_in_browser == 1
    assert stand_in_google.refreshed_access_tokens() >= refreshed_before + 2


async def test_address_with_a_slash_at_the_end_leads_to_the_public_address(
    live_server,
):
    """The server sends /mcp/ to /mcp. Behind Caddy it gets the request without
    HTTPS, and the new address must still start with https://."""
    async with live_server.http_client() as http:
        response = await http.post(f"{live_server.url}/mcp/")

    assert response.status_code == 307
    assert response.headers["Location"] == f"{live_server.url}/mcp"


async def test_foreign_host_and_foreign_website_are_refused(
    live_server, against_production_containers
):
    """A website in the browser of an app user must not reach the server."""
    async with live_server.http_client() as http:
        foreign_host = await http.post(
            f"{live_server.url}/mcp", headers={"Host": "attacker.example"}
        )
        foreign_website = await http.post(
            f"{live_server.url}/mcp", headers={"Origin": "https://attacker.example"}
        )

    if against_production_containers:
        # Caddy knows no site with this name. It answers itself, with nothing, and
        # the server never gets the request.
        assert (foreign_host.status_code, foreign_host.content) == (200, b"")
    else:
        assert foreign_host.status_code == 421
    assert foreign_website.status_code == 403
