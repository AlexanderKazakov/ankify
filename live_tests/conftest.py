"""The live tests: the real public server as a process, a real MCP client, a real browser.

Only Google is replaced, by `stand_in_google.py`. Run them with

    uv run pytest live_tests

They need Postgres from deployment/development/compose.yaml and the Chromium of
Playwright (`uv run playwright install --no-shell chromium`). `--show-browser` shows
the browser window. A failed test leaves its files in live_tests/results/.
"""

import os
import shutil
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from fastmcp import Client
from key_value.aio.stores.memory import MemoryStore
from playwright.async_api import Browser, BrowserContext, Playwright, async_playwright

from tests.database_fixture import new_test_database
from tests.unit.mcp.public_server_for_tests import free_port

from .browser import ONLY_THIS_COMPUTER, keep_pages
from .live_server import PROJECT_DIRECTORY, LiveServer
from .mcp_client import SignInThroughBrowser, mcp_client
from .stand_in_google import StandInAccount, StandInGoogle

load_dotenv()

RESULTS_DIRECTORY = PROJECT_DIRECTORY / "live_tests" / "results"

# The test accounts of the stand-in Google.
OWNER = "owner@example.com"
SECOND = "second@example.com"
THIRD = "third@example.com"
# On the list of the server, but Google did not confirm the email address.
UNCONFIRMED = "unconfirmed@example.com"
# Not on the list of the server.
STRANGER = "stranger@example.com"

GOOGLE_CLIENT_ID = "live-test-client-id"
GOOGLE_CLIENT_SECRET = "live-test-client-secret"

# Small enough that a test reaches it with two tiny decks. All tests together make
# fewer notes than this with one account, except the test of this limit.
NOTES_PER_APP_USER_PER_DAY = 5

# Everything runs on this computer, so a browser step that takes longer has failed.
MILLISECONDS_FOR_BROWSER_STEP = 10_000

_AZURE_KEY = os.environ.get("ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY")
_AZURE_REGION = os.environ.get("ANKIFY__PROVIDERS__AZURE__REGION")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--show-browser",
        action="store_true",
        help="Show the browser window of the live tests.",
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """All live tests run in one event loop, so they can share the server and the
    browser."""
    live_tests = Path(__file__).parent
    for item in items:
        # In a run together with the other tests, `items` has their tests too.
        if item.path.is_relative_to(live_tests) and pytest_asyncio.is_async_test(item):
            item.add_marker(pytest.mark.asyncio(loop_scope="session"), append=False)
            item.add_marker(
                pytest.mark.filterwarnings("ignore:Using in-memory token storage")
            )


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    """Lets a fixture see whether its test failed."""
    outcome = yield
    report = outcome.get_result()
    if report.when == "call":
        item.stash[_FAILED] = report.failed


_FAILED = pytest.StashKey[bool]()


def has_failed(request: pytest.FixtureRequest) -> bool:
    return request.node.stash.get(_FAILED, False)


def results_directory_of(request: pytest.FixtureRequest) -> Path:
    return RESULTS_DIRECTORY / request.node.name


@pytest.fixture(scope="session")
def results_directory() -> Path:
    """Empty at the start of every run."""
    shutil.rmtree(RESULTS_DIRECTORY, ignore_errors=True)
    RESULTS_DIRECTORY.mkdir(parents=True)
    return RESULTS_DIRECTORY


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def live_database_url() -> AsyncIterator[str]:
    try:
        async with new_test_database() as url:
            yield url
    except pytest.skip.Exception as e:
        # A live run without a database must not look like a run without problems.
        pytest.fail(str(e))


@pytest.fixture(scope="session")
def server_port() -> int:
    return free_port()


@pytest.fixture(scope="session")
def stand_in_google(server_port: int) -> StandInGoogle:
    return StandInGoogle(
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        redirect_uri=f"http://localhost:{server_port}/auth/callback",
        accounts=[
            StandInAccount(OWNER, "stand-in-account-1"),
            StandInAccount(SECOND, "stand-in-account-2"),
            StandInAccount(THIRD, "stand-in-account-3"),
            StandInAccount(UNCONFIRMED, "stand-in-account-4", email_verified=False),
            StandInAccount(STRANGER, "stand-in-account-5"),
        ],
    )


@pytest.fixture(scope="session")
def stand_in_google_url(stand_in_google: StandInGoogle) -> Iterator[str]:
    with stand_in_google.running(free_port()) as url:
        yield url


@pytest.fixture(scope="session")
def live_server(
    results_directory: Path,
    live_database_url: str,
    server_port: int,
    stand_in_google_url: str,
) -> Iterator[LiveServer]:
    settings = {
        "PUBLIC_SERVER__DECKS_DIRECTORY": str(results_directory / "decks"),
        "DATABASE__URL": live_database_url,
        "SIGN_IN__GOOGLE_CLIENT_ID": GOOGLE_CLIENT_ID,
        "SIGN_IN__GOOGLE_CLIENT_SECRET": GOOGLE_CLIENT_SECRET,
        "SIGN_IN__ALLOWED_EMAILS": f"{OWNER}, {SECOND}, {THIRD}, {UNCONFIRMED}",
        # Without a key the server does not start. The tests with speech are skipped.
        "PROVIDERS__AZURE__SUBSCRIPTION_KEY": _AZURE_KEY or "no-azure-key",
        "USAGE_LIMITS__NOTES_PER_APP_USER_PER_DAY": str(NOTES_PER_APP_USER_PER_DAY),
    }
    if _AZURE_REGION:
        settings["PROVIDERS__AZURE__REGION"] = _AZURE_REGION
    server = LiveServer(
        port=server_port,
        stand_in_google_url=stand_in_google_url,
        log_file=results_directory / "server.log",
        settings=settings,
    )
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def real_speech() -> None:
    """For tests that send requests to Azure Speech."""
    if not _AZURE_KEY:
        pytest.skip("Azure key not available")


@pytest.fixture(autouse=True)
def server_log_of_failed_test(
    request: pytest.FixtureRequest, live_server: LiveServer
) -> Iterator[None]:
    """Shows what the server logged during a failed test."""
    length_before = len(live_server.log_text())
    yield
    if has_failed(request):
        request.node.add_report_section(
            "teardown", "live server log", live_server.log_text()[length_before:]
        )


# Browser


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def playwright() -> AsyncIterator[Playwright]:
    async with async_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def headless(request: pytest.FixtureRequest) -> bool:
    return not request.config.getoption("--show-browser")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def browser(playwright: Playwright, headless: bool) -> AsyncIterator[Browser]:
    browser = await playwright.chromium.launch(
        # The complete Chromium and not the smaller browser without a window.
        channel="chromium",
        headless=headless,
        args=[ONLY_THIS_COMPUTER],
    )
    yield browser
    await browser.close()


@pytest_asyncio.fixture(loop_scope="session")
async def browser_context(
    browser: Browser, request: pytest.FixtureRequest
) -> AsyncIterator[BrowserContext]:
    """A browser without cookies. A failed test leaves its pages and a Playwright
    trace."""
    context = await browser.new_context()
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


# MCP clients


@pytest.fixture(scope="session")
def sign_ins() -> dict[str, MemoryStore]:
    """The sign-in of each account, kept for all tests."""
    return {}


@pytest.fixture
def mcp_client_of(
    live_server: LiveServer,
    stand_in_google_url: str,
    browser_context: BrowserContext,
    sign_ins: dict[str, MemoryStore],
) -> Callable[[str], Client]:
    """Gives an MCP client of the account. Only its first client in a run signs in
    through the browser."""

    def client(account: str) -> Client:
        sign_in = SignInThroughBrowser(
            browser_context,
            account,
            stand_in_google_url,
            token_storage=sign_ins.setdefault(account, MemoryStore()),
        )
        return mcp_client(live_server.url, sign_in)

    return client
