"""The clicks of an app user in a real browser, and what to keep of a failed test."""

import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from playwright.async_api import BrowserContext, Page

from .stand_in_google import SIGN_IN_PATH

# The browser of the tests reaches only this computer. So a test can never send
# something to Google or to another real service. A name that ends with .localhost is
# always this computer.
ONLY_THIS_COMPUTER = (
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE *.localhost, "
    "EXCLUDE 127.0.0.1"
)
# For the production containers: Caddy signs the certificate of mcp.localhost itself,
# and Chromium has no setting to trust one more certificate authority.
ACCEPTS_EVERY_CERTIFICATE = "--ignore-certificate-errors"


async def approve_and_choose_account(
    page: Page,
    account: str,
    stand_in_google_url: str,
    before_account_click: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Clicks through an open sign-in: the question of the server, then the stand-in
    Google."""
    await page.get_by_role("button", name="Allow Access").click()
    await page.wait_for_url(re.compile(re.escape(stand_in_google_url + SIGN_IN_PATH)))
    if before_account_click is not None:
        await before_account_click()
    await page.get_by_role("button", name=account, exact=True).click()


async def keep_pages(context: BrowserContext, directory: Path) -> None:
    """Writes a picture and the HTML of every open page into the directory."""
    directory.mkdir(parents=True, exist_ok=True)
    for number, page in enumerate(context.pages, start=1):
        try:
            await page.screenshot(path=directory / f"page-{number}.png")
            html = f"<!-- {page.url} -->\n{await page.content()}"
            (directory / f"page-{number}.html").write_text(html, encoding="utf-8")
        except Exception as e:
            # A page that is closing has no picture. The other pages are still kept.
            (directory / f"page-{number}.txt").write_text(
                f"{page.url}\nThis page could not be kept: {e}", encoding="utf-8"
            )
