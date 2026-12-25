"""The Chrome extension in a real Chromium, connected with the live server."""

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from fastmcp import Client
from key_value.aio.stores.memory import MemoryStore
from playwright.async_api import BrowserContext, Page, Playwright, expect

from .accounts import OWNER, SECOND, STRANGER, THIRD
from .browser import approve_and_choose_account, keep_pages
from .conftest import (
    MILLISECONDS_FOR_BROWSER_STEP,
    has_failed,
    results_directory_of,
)
from .live_server import PROJECT_DIRECTORY, LiveServer
from .mcp_client import SignInThroughBrowser, mcp_client

SECONDS_FOR_UPLOAD = 10


@pytest.fixture(scope="session")
def extension_directory(
    tmp_path_factory: pytest.TempPathFactory, live_server: LiveServer
) -> Path:
    """A copy of the extension that may reach the live server from the start.

    The real extension asks the app user for this permission. No test can click
    the answer, because Chrome shows the question outside of the page.
    """
    directory = tmp_path_factory.mktemp("extension") / "chrome-extension"
    shutil.copytree(
        PROJECT_DIRECTORY / "chrome-extension",
        directory,
        ignore=shutil.ignore_patterns("tests"),
    )
    manifest_file = directory / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    address = urlsplit(live_server.url)
    # A permission of Chrome has no port.
    permission = f"{address.scheme}://{address.hostname}/*"
    if permission in manifest["optional_host_permissions"]:
        manifest["optional_host_permissions"].remove(permission)
    manifest["host_permissions"].append(permission)
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return directory


@pytest_asyncio.fixture(loop_scope="session")
async def browser_with_extension(
    playwright: Playwright,
    headless: bool,
    browser_arguments: list[str],
    extension_directory: Path,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> AsyncIterator[BrowserContext]:
    """A new Chrome profile with the extension installed."""
    context = await playwright.chromium.launch_persistent_context(
        str(tmp_path / "chrome-profile"),
        channel="chromium",
        headless=headless,
        args=[
            *browser_arguments,
            f"--disable-extensions-except={extension_directory}",
            f"--load-extension={extension_directory}",
        ],
    )
    context.set_default_timeout(MILLISECONDS_FOR_BROWSER_STEP)
    await context.tracing.start(screenshots=True, snapshots=True)
    yield context
    if has_failed(request):
        directory = results_directory_of(request)
        await keep_pages(context, directory)
        await context.tracing.stop(path=directory / "browser-trace.zip")
    else:
        await context.tracing.stop()
    await context.close()


async def open_popup(context: BrowserContext) -> Page:
    """The popup of the extension as a page. It is the same HTML file."""
    workers = context.service_workers
    worker = workers[0] if workers else await context.wait_for_event("serviceworker")
    extension_id = worker.url.split("/")[2]
    popup = await context.new_page()
    await popup.goto(f"chrome-extension://{extension_id}/popup.html")
    return popup


async def connect(
    popup: Page, server_url: str, account: str, stand_in_google_url: str
) -> None:
    """The app user enters the address of the server and signs in."""
    await popup.get_by_role("button", name="Use a public server").click()
    await popup.locator("#server-url").fill(server_url)
    async with popup.context.expect_page() as sign_in_window:
        await popup.get_by_role("button", name="Connect").click()
    await approve_and_choose_account(
        await sign_in_window.value, account, stand_in_google_url
    )


async def add_text(popup: Page, text: str) -> None:
    await popup.locator("#input").fill(text)
    await popup.locator("#input").press("Enter")


async def new_input(client: Client) -> str:
    result = await client.call_tool("get_new_input_from_Chrome_extension", {})
    return result.data


async def new_input_with(client: Client, text: str) -> str:
    """Asks the server until its answer contains the text. The extension uploads a
    moment after the last change."""
    async with asyncio.timeout(SECONDS_FOR_UPLOAD):
        while True:
            answer = await new_input(client)
            if text in answer:
                return answer
            await asyncio.sleep(0.3)


async def test_ai_client_gets_each_text_of_the_extension_once(
    live_server, browser_with_extension, stand_in_google_url, mcp_client_of
):
    popup = await open_popup(browser_with_extension)
    await expect(popup.locator("#server-status")).to_have_text(
        "Writes files for the local server"
    )

    await connect(popup, live_server.url, OWNER, stand_in_google_url)

    host = urlsplit(live_server.url).netloc
    await expect(popup.locator("#server-status")).to_have_text(f"Sends to {host}")
    await expect(popup.locator("#server-error")).to_be_hidden()

    async with mcp_client_of(OWNER) as client:
        await add_text(popup, "der Schmetterling")
        first = await new_input_with(client, "der Schmetterling")
        assert "1 of them new" in first

        await add_text(popup, "die Raupe")
        second = await new_input_with(client, "die Raupe")
        assert "der Schmetterling" not in second
        assert "2 in 1 browser, 1 of them new" in second

        assert "none of them new" in await new_input(client)


async def test_disconnect_deletes_the_input_on_the_server(
    live_server, browser_with_extension, stand_in_google_url, mcp_client_of
):
    # The server keeps the input for each account and browser. The other test leaves
    # the input of its browser there, so this test uses another account.
    popup = await open_popup(browser_with_extension)
    await add_text(popup, "die Biene")
    await connect(popup, live_server.url, SECOND, stand_in_google_url)

    async with mcp_client_of(SECOND) as client:
        # The text from before the connection is uploaded too.
        await new_input_with(client, "die Biene")

        await popup.get_by_role("button", name="Disconnect").click()
        await popup.locator("#server-confirm").click()
        await expect(popup.locator("#server-status")).to_have_text(
            "Writes files for the local server"
        )

        assert "has sent nothing for this user yet" in await new_input(client)


async def test_extension_uploads_after_the_end_of_its_access_token(
    live_server,
    browser_with_extension,
    browser_context,
    stand_in_google,
    stand_in_google_url,
    access_tokens_for_2_seconds,
):
    """The extension needs a new access token for every upload. Each refresh token
    works one time."""
    refreshed_before = stand_in_google.refreshed_access_tokens()
    popup = await open_popup(browser_with_extension)
    await connect(popup, live_server.url, THIRD, stand_in_google_url)
    sign_in = SignInThroughBrowser(
        browser_context, THIRD, stand_in_google_url, token_storage=MemoryStore()
    )

    async with mcp_client(live_server, sign_in) as client:
        for text in ["die Ameise", "der Käfer", "die Libelle"]:
            await asyncio.sleep(3)
            await add_text(popup, text)
            assert "1 of them new" in await new_input_with(client, text)

    await expect(popup.locator("#server-error")).to_be_hidden()
    await expect(popup.locator("#write-error")).to_be_hidden()
    # The extension and the MCP client, each for 3 texts.
    assert stand_in_google.refreshed_access_tokens() >= refreshed_before + 6


async def test_extension_shows_that_the_server_refuses_the_account(
    live_server, browser_with_extension, stand_in_google_url
):
    popup = await open_popup(browser_with_extension)

    await connect(popup, live_server.url, STRANGER, stand_in_google_url)

    await expect(popup.locator("#server-error")).to_have_text(
        "The server does not accept this account or the sign-in has ended."
    )
    await expect(popup.locator("#server-status")).to_have_text(
        "Writes files for the local server"
    )
