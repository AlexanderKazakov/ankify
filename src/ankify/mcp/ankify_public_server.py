"""The public Ankify server. It speaks MCP over HTTP at the path /mcp."""

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
import fastmcp
import uvicorn
from dotenv import load_dotenv
from fastmcp.server.auth import AuthProvider
from fastmcp.server.dependencies import get_context
from sse_starlette.sse import AppStatus
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from ..chrome_extension.server_input import ExtensionInput
from ..database import open_database
from ..deck_builder import build_deck
from ..logging import get_logger
from ..settings import NoteType, ProviderAccessSettings, Text2SpeechSettings
from ..tts.tts_manager import TTSManager
from ..usage_limits import DailyUsage, check_deck_size
from ..vocab_entry import VocabEntry
from .convert_tool import register_convert_tool
from .deck_links import DeckLinks, register_deck_download
from .extension_input_tool import format_new_input, register_extension_input_tool
from .extension_upload import register_extension_upload
from .public_server_settings import (
    PublicServerSettings,
    SettingsError,
    read_public_server_settings,
)
from .server_setup import configure_server_logging, create_ankify_server
from .sign_in import (
    GoogleSignIn,
    current_app_user_id,
    delete_old_sign_in_data,
)

logger = get_logger("ankify.mcp.public_server")

MCP_PATH = "/mcp"

# A deployment stops the old server. Decks that are being built get this time to finish.
SECONDS_TO_FINISH_OPEN_REQUESTS = 60

SECONDS_BETWEEN_DELETIONS = 10 * 60


async def _keep_deleting_old_data(
    deck_links: DeckLinks, database: asyncpg.Pool
) -> None:
    """Runs until it is cancelled. The first deletion is at once."""
    while True:
        try:
            await asyncio.to_thread(deck_links.delete_old_files)
            await delete_old_sign_in_data(database)
        except Exception:
            # A problem now must not stop the deletions after the next wait.
            logger.exception("Old data could not be deleted")
        await asyncio.sleep(SECONDS_BETWEEN_DELETIONS)


def create_public_server(
    settings: PublicServerSettings, database: asyncpg.Pool, sign_in: AuthProvider
) -> fastmcp.FastMCP:
    decks_directory = settings.public_server.decks_directory
    deck_links = DeckLinks(decks_directory, settings.public_server.origin)

    @asynccontextmanager
    async def lifespan(server: fastmcp.FastMCP) -> AsyncIterator[dict[str, TTSManager]]:
        """FastMCP runs the first part at server start and the last part at server stop."""
        tts_manager = TTSManager(
            Text2SpeechSettings(
                default_provider="azure",
                max_parallel_requests=settings.tts.max_parallel_requests,
            ),
            ProviderAccessSettings(azure=settings.providers.azure),
        )
        deletion = asyncio.create_task(_keep_deleting_old_data(deck_links, database))
        try:
            yield {"tts_manager": tts_manager}
        finally:
            deletion.cancel()
            await tts_manager.aclose()

    server = create_ankify_server(
        lifespan=lifespan,
        auth=sign_in,
        # Internal errors go only to the log, and not to the app user.
        mask_error_details=True,
    )
    limits = settings.usage_limits
    daily_usage = DailyUsage(database, limits)

    async def make_deck(
        entries: list[VocabEntry], deck_name: str, note_type: NoteType
    ) -> str:
        tts_manager: TTSManager = get_context().lifespan_context["tts_manager"]
        check_deck_size(entries, limits)
        await daily_usage.count_deck(
            current_app_user_id(),
            notes=len(entries),
            tts_characters=tts_manager.billable_characters(entries),
        )
        deck_file = await build_deck(
            entries, deck_name, note_type, tts_manager, decks_directory
        )
        return deck_links.link(deck_file)

    register_convert_tool(
        server,
        make_deck,
        end_of_description=(
            "Limits:\n"
            f"    - at most {limits.characters_per_note_side} characters per note side\n"
            f"    - at most {limits.notes_per_deck} notes per deck. Split a longer table into\n"
            "      several decks with the same deck name.\n\n"
            "Returns:\n"
            "    HTTPS link to the generated .apkg file. Always give this link to the user.\n"
            "    The user downloads the file and opens it, and then Anki imports the deck.\n"
            "    The link works for 24 hours and needs no sign-in."
        ),
    )
    register_deck_download(server, deck_links)

    extension_input = ExtensionInput(database)

    async def take_new_input() -> str:
        phrases, texts = await extension_input.take_new(current_app_user_id())
        if phrases.snapshot_files == 0 and texts.text_input_files == 0:
            return (
                "The Ankify Chrome extension has sent nothing for this user yet. The "
                "user must install it and connect it with this server in its popup."
            )
        return format_new_input(
            phrases, texts, phrases_place="browser", texts_place="browser"
        )

    register_extension_input_tool(
        server,
        take_new_input,
        description_of_empty_result=(
            "When the extension has sent nothing yet, what the user must do."
        ),
    )
    register_extension_upload(server, extension_input)
    _register_health_check(server, database)
    return server


def _register_health_check(server: fastmcp.FastMCP, database: asyncpg.Pool) -> None:
    """Status 200 when the server can use its database. A deployment waits for it."""

    @server.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> Response:
        try:
            async with asyncio.timeout(3):
                await database.fetchval("SELECT 1")
        except Exception:
            logger.exception("The database does not answer")
            return PlainTextResponse("The database does not answer", status_code=503)
        return PlainTextResponse("ok")


def create_http_app(
    settings: PublicServerSettings, database: asyncpg.Pool, sign_in: AuthProvider
) -> Starlette:
    return create_public_server(settings, database, sign_in).http_app(
        path=MCP_PATH,
        # The server keeps nothing in memory between two requests of an MCP client.
        # So a restart does not break the connected MCP clients.
        stateless_http=True,
        # The answer is an event stream. The server sends a keep-alive message every
        # 15 seconds while a deck is built, so that the connection is never silent.
        json_response=False,
        host_origin_protection=True,
        allowed_hosts=[settings.public_server.url.host],
        # The Chrome extension sends its own address as the origin. Its requests need an
        # access token and use no cookies, so the id of the extension does not matter.
        allowed_origins=[settings.public_server.origin, "chrome-extension://*"],
    )


async def run_public_server(settings: PublicServerSettings) -> None:
    # Without this call the event streams end at once when the server gets the signal to
    # stop. Then SECONDS_TO_FINISH_OPEN_REQUESTS has no effect and open decks are lost.
    AppStatus.disable_automatic_graceful_drain()
    async with open_database(settings.database.url.get_secret_value()) as database:
        sign_in = GoogleSignIn(
            settings.sign_in, settings.public_server.origin, database
        )
        server = uvicorn.Server(
            uvicorn.Config(
                create_http_app(settings, database, sign_in),
                host=settings.public_server.listen_address,
                port=settings.public_server.listen_port,
                timeout_graceful_shutdown=SECONDS_TO_FINISH_OPEN_REQUESTS,
                # Caddy says in a header that the app user used HTTPS. Without this line the
                # server redirects /mcp/ to an address with http://. Only Caddy can reach
                # this server, so every sender can be trusted.
                forwarded_allow_ips="*",
                # The access log would contain the deck links, and they work without
                # sign-in.
                access_log=False,
            )
        )
        await server.serve()


def main() -> None:
    load_dotenv()
    configure_server_logging()
    try:
        settings = read_public_server_settings()
    except SettingsError as e:
        sys.exit(str(e))
    asyncio.run(run_public_server(settings))


if __name__ == "__main__":
    main()
