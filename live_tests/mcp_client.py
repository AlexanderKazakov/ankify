"""A real MCP client that signs in through the browser of the tests."""

import asyncio

from fastmcp import Client
from fastmcp.client.auth import OAuth
from fastmcp.client.transports import StreamableHttpTransport
from key_value.aio.protocols import AsyncKeyValue
from playwright.async_api import BrowserContext

from .browser import approve_and_choose_account
from .live_server import LiveServer

SECONDS_FOR_SIGN_IN = 30


class SignInThroughBrowser(OAuth):
    """The OAuth helper of FastMCP opens the default browser of the computer and waits
    for a person. This one opens a page in the browser of the tests and clicks itself.

    `token_storage` keeps the sign-in. A second client with the same storage needs no
    browser.
    """

    def __init__(
        self,
        browser_context: BrowserContext,
        account: str,
        stand_in_google_url: str,
        token_storage: AsyncKeyValue,
    ) -> None:
        super().__init__(
            client_name="Live test MCP client",
            token_storage=token_storage,
            callback_timeout=SECONDS_FOR_SIGN_IN,
        )
        self._browser_context = browser_context
        self._account = account
        self._stand_in_google_url = stand_in_google_url
        self._clicks: asyncio.Task | None = None
        self.sign_ins_in_browser = 0

    async def redirect_handler(self, authorization_url: str) -> None:
        # FastMCP starts the server for the callback only after this method.
        self.sign_ins_in_browser += 1
        self._clicks = asyncio.create_task(self._click_through(authorization_url))

    async def _click_through(self, authorization_url: str) -> None:
        page = await self._browser_context.new_page()
        try:
            await page.goto(authorization_url)
            await approve_and_choose_account(
                page,
                self._account,
                self._stand_in_google_url,
                before_account_click=self._callback_server_listens,
            )
            await page.wait_for_url(
                f"http://localhost:{self.redirect_port}/callback?**"
            )
        finally:
            await page.close()

    async def _callback_server_listens(self) -> None:
        async with asyncio.timeout(10):
            while True:
                try:
                    _, writer = await asyncio.open_connection(
                        "localhost", self.redirect_port
                    )
                except OSError:
                    await asyncio.sleep(0.05)
                    continue
                writer.close()
                return

    async def callback_handler(self) -> tuple[str, str | None]:
        assert self._clicks is not None
        callback = asyncio.ensure_future(super().callback_handler())
        await asyncio.wait(
            {callback, self._clicks}, return_when=asyncio.FIRST_COMPLETED
        )
        if self._clicks.done() and self._clicks.exception() is not None:
            # The error of the browser says more than the timeout of the callback.
            callback.cancel()
            raise self._clicks.exception()
        result = await callback
        await self._clicks
        return result


def mcp_client(server: LiveServer, sign_in: SignInThroughBrowser) -> Client:
    return Client(
        StreamableHttpTransport(
            f"{server.url}/mcp", auth=sign_in, verify=server.trusted_certificates
        )
    )
