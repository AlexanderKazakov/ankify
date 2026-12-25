"""The live tests: the real public server, a real MCP client, a real browser.

Only Google is replaced, by `stand_in_google.py`. Run them with

    uv run pytest live_tests
    uv run pytest live_tests --production-containers
    uv run pytest live_tests --ai-client

The first command runs the server as a process on this computer. It needs Postgres
from deployment/development/compose.yaml. The second command runs the same journeys
against the containers of deployment/production: the image, Caddy with HTTPS and
Postgres. It needs Docker. The third command runs also the journeys where a real AI
model calls the tools. It needs Claude Code with a sign-in and uses that account.

Both need the Chromium of Playwright (`uv run playwright install --no-shell chromium`).
`--show-browser` shows the browser window. A failed test leaves its files in
live_tests/results/.
"""

import os
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from fastmcp import Client
from key_value.aio.stores.memory import MemoryStore
from playwright.async_api import Browser, BrowserContext, Playwright, async_playwright

from tests.database_fixture import new_test_database
from tests.unit.mcp.public_server_for_tests import free_port

from .accounts import (
    ALLOWED_EMAILS,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    stand_in_google_for,
)
from .browser import ACCEPTS_EVERY_CERTIFICATE, ONLY_THIS_COMPUTER, keep_pages
from .claude_code import MODEL_BY_DEFAULT, ClaudeCode
from .live_server import PROJECT_DIRECTORY, HiddenValues, LiveServer
from .mcp_client import SignInThroughBrowser, mcp_client
from .production_containers import ProductionContainers
from .server_process import ServerProcess, server_process_url
from .stand_in_google import ACCESS_TOKEN_SECONDS_OF_GOOGLE, StandInGoogleRemote

load_dotenv()

RESULTS_DIRECTORY = PROJECT_DIRECTORY / "live_tests" / "results"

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
    parser.addoption(
        "--production-containers",
        action="store_true",
        help="Run the live tests against the containers of deployment/production: "
        "the image, Caddy with HTTPS and Postgres.",
    )
    parser.addoption(
        "--ai-client",
        action="store_true",
        help="Run the journeys with a real AI model too: Claude Code talks with the "
        "app user and calls the tools. They use the Claude account of this computer.",
    )
    parser.addoption(
        "--ai-client-model",
        default=MODEL_BY_DEFAULT,
        help="The model of Claude Code for --ai-client: haiku, sonnet, opus or the "
        "full name of a model. Default: %(default)s.",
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


@pytest.fixture(scope="session")
def against_production_containers(request: pytest.FixtureRequest) -> bool:
    return request.config.getoption("--production-containers")


@pytest.fixture(scope="session")
def server_settings() -> HiddenValues:
    """The ANKIFY__ settings of the server that are the same for the process and for
    the containers, without `ANKIFY__`."""
    settings = HiddenValues(
        {
            "SIGN_IN__GOOGLE_CLIENT_ID": GOOGLE_CLIENT_ID,
            "SIGN_IN__GOOGLE_CLIENT_SECRET": GOOGLE_CLIENT_SECRET,
            "SIGN_IN__ALLOWED_EMAILS": ALLOWED_EMAILS,
            # Without a key the server does not start. The tests with speech are
            # skipped.
            "PROVIDERS__AZURE__SUBSCRIPTION_KEY": _AZURE_KEY or "no-azure-key",
            "USAGE_LIMITS__NOTES_PER_APP_USER_PER_DAY": str(NOTES_PER_APP_USER_PER_DAY),
        }
    )
    if _AZURE_REGION:
        settings["PROVIDERS__AZURE__REGION"] = _AZURE_REGION
    return settings


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def live_database_url() -> AsyncIterator[str]:
    try:
        async with new_test_database() as url:
            yield url
    except pytest.skip.Exception as e:
        # A live run without a database must not look like a run without problems.
        pytest.fail(str(e))


@pytest.fixture(scope="session")
def server_process(
    results_directory: Path, live_database_url: str, server_settings: HiddenValues
) -> Iterator[ServerProcess]:
    """The server as a process on this computer, with the stand-in Google in a
    thread."""
    port = free_port()
    stand_in_google = stand_in_google_for(server_process_url(port))
    with stand_in_google.running(free_port()) as stand_in_google_url:
        server = ServerProcess(
            port=port,
            stand_in_google_url=stand_in_google_url,
            log_file=results_directory / "server.log",
            settings=HiddenValues(
                {
                    "PUBLIC_SERVER__DECKS_DIRECTORY": str(results_directory / "decks"),
                    "DATABASE__URL": live_database_url,
                    **server_settings,
                }
            ),
        )
        server.start()
        try:
            yield server
        finally:
            server.stop()


@pytest.fixture(scope="session")
def production_containers(
    against_production_containers: bool,
    results_directory: Path,
    server_settings: HiddenValues,
) -> Iterator[ProductionContainers]:
    """The containers of deployment/production on this computer. A test that asks for
    them is skipped in a run with the server process."""
    if not against_production_containers:
        pytest.skip("Only with --production-containers")
    containers = ProductionContainers(
        https_port=free_port(),
        http_port=free_port(),
        stand_in_google_port=free_port(),
        results_directory=results_directory,
        settings=server_settings,
    )
    containers.start()
    try:
        yield containers
    finally:
        containers.stop()


@pytest.fixture(scope="session")
def live_server(
    request: pytest.FixtureRequest, against_production_containers: bool
) -> LiveServer:
    """The public server of this run."""
    return request.getfixturevalue(
        "production_containers" if against_production_containers else "server_process"
    )


@pytest.fixture(scope="session")
def stand_in_google_url(live_server: LiveServer) -> str:
    return live_server.stand_in_google_url


@pytest.fixture(scope="session")
def stand_in_google(stand_in_google_url: str) -> StandInGoogleRemote:
    return StandInGoogleRemote(stand_in_google_url)


@pytest.fixture
def access_tokens_for_2_seconds(stand_in_google: StandInGoogleRemote) -> Iterator[None]:
    """Google gives access tokens for one hour. In a test with this fixture they end
    after 2 seconds, so the server and its clients must get new ones."""
    stand_in_google.set_access_token_seconds(2)
    yield
    stand_in_google.set_access_token_seconds(ACCESS_TOKEN_SECONDS_OF_GOOGLE)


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


@pytest.fixture(scope="session")
def browser_arguments(against_production_containers: bool) -> list[str]:
    """For every Chromium that the tests start."""
    if against_production_containers:
        return [ONLY_THIS_COMPUTER, ACCEPTS_EVERY_CERTIFICATE]
    return [ONLY_THIS_COMPUTER]


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def browser(
    playwright: Playwright, headless: bool, browser_arguments: list[str]
) -> AsyncIterator[Browser]:
    browser = await playwright.chromium.launch(
        # The complete Chromium and not the smaller browser without a window.
        channel="chromium",
        headless=headless,
        args=browser_arguments,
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
        return mcp_client(live_server, sign_in)

    return client


# A real AI model as the AI client

_US_DOLLARS_OF_CONVERSATIONS = pytest.StashKey[list[float]]()


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    """Says at the end of the run how much of the Claude account the run used."""
    costs = config.stash.get(_US_DOLLARS_OF_CONVERSATIONS, [])
    if costs:
        terminalreporter.write_line(
            f"AI client: {len(costs)} conversations with Claude Code, "
            f"{sum(costs):.2f} US dollars in the prices of the Claude API"
        )


@pytest.fixture(scope="session")
def ai_client_model(
    request: pytest.FixtureRequest, against_production_containers: bool
) -> str:
    """The model of Claude Code. A test that asks for it is skipped in a run without
    --ai-client."""
    if not request.config.getoption("--ai-client"):
        pytest.skip("Only with --ai-client")
    if against_production_containers:
        # These journeys test what the model does with the tools. The containers
        # change nothing about that, and Claude Code does not trust their certificate.
        pytest.skip("The AI client runs only against the server process")
    if shutil.which("claude") is None:
        pytest.fail("--ai-client needs Claude Code: the command `claude` is missing")
    return request.config.getoption("--ai-client-model")


@pytest_asyncio.fixture(loop_scope="session")
async def claude_code_of(
    request: pytest.FixtureRequest,
    ai_client_model: str,
    live_server: LiveServer,
    mcp_client_of: Callable[[str], Client],
    tmp_path: Path,
) -> AsyncIterator[Callable[[str], Awaitable[ClaudeCode]]]:
    """Starts a conversation of the account with Claude Code as its AI client.

    The conversation is written to live_tests/results/<test name>/. Claude Code keeps
    its own transcript of a failed test, and the report names the file.
    """
    conversations: list[ClaudeCode] = []

    async def claude_code(account: str) -> ClaudeCode:
        # The sign-in of the account, through the browser if it has none yet.
        client = mcp_client_of(account)
        async with client:
            access_token = client.transport.auth.context.current_tokens.access_token
        number = len(conversations) + 1
        conversation = ClaudeCode(
            server_url=live_server.url,
            access_token=access_token,
            model=ai_client_model,
            configuration_file=tmp_path / f"mcp-servers-{number}.json",
            conversation_file=results_directory_of(request)
            / f"conversation-{number}.md",
        )
        conversations.append(conversation)
        return conversation

    yield claude_code
    costs = request.config.stash.setdefault(_US_DOLLARS_OF_CONVERSATIONS, [])
    for conversation in conversations:
        costs.append(conversation.us_dollars)
        if has_failed(request):
            request.node.add_report_section(
                "teardown",
                "conversation with Claude Code",
                f"{conversation.conversation_text()}\n"
                f"Transcript of Claude Code: {conversation.transcript_file()}",
            )
        else:
            conversation.remove_transcript()
