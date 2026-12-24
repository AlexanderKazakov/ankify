"""The local Ankify server. It runs on the computer of the app user, over stdio."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

import fastmcp
from dotenv import load_dotenv
from fastmcp.server.dependencies import get_context
from fastmcp.utilities.logging import get_logger
from pydantic import Field

from ankify import anki_desktop
from ankify.chrome_extension import files as chrome_extension_files
from ankify.chrome_extension import google_translate_saved, text_input
from ankify.deck_builder import build_deck
from ankify.mcp.convert_tool import register_convert_tool
from ankify.mcp.extension_input_tool import (
    format_new_input,
    register_extension_input_tool,
)
from ankify.mcp.server_setup import configure_server_logging, create_ankify_server
from ankify.platforms.downloads import ankify_folder
from ankify.settings import (
    AWSProviderAccess,
    AzureProviderAccess,
    NoteType,
    ProviderAccessSettings,
    Text2SpeechSettings,
)
from ankify.tts.tts_manager import TTSManager
from ankify.vocab_entry import VocabEntry

logger = get_logger(__name__)

configure_server_logging()

load_dotenv()

# Where the finished .apkg files are written: the folder `ankify` in the Downloads
# folder of the system. Everything in that folder is for the app user and can be
# deleted at any time. The server state stays in ~/ankify. The folder is created by
# the first deck, not at server start, because macOS asks the app user for permission
# on the first access to the Downloads folder.
decks_directory = ankify_folder()

# Not set: the default of the TTS provider is used.
max_parallel_requests = os.getenv("ANKIFY__TTS__MAX_PARALLEL_REQUESTS") or None

azure_subscription_key = os.getenv("ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY")
if azure_subscription_key:
    tts_settings = Text2SpeechSettings(
        default_provider="azure",
        max_parallel_requests=max_parallel_requests,
    )
    provider_settings = ProviderAccessSettings(
        azure=AzureProviderAccess(
            subscription_key=azure_subscription_key,
        ),
    )
    logger.info("Using Azure TTS provider: %s", provider_settings.azure)
elif os.getenv("ANKIFY__PROVIDERS__AWS__ACCESS_KEY_ID"):
    tts_settings = Text2SpeechSettings(
        default_provider="aws",
        max_parallel_requests=max_parallel_requests,
    )
    provider_settings = ProviderAccessSettings(
        aws=AWSProviderAccess(
            access_key_id=os.getenv("ANKIFY__PROVIDERS__AWS__ACCESS_KEY_ID"),
            secret_access_key=os.getenv("ANKIFY__PROVIDERS__AWS__SECRET_ACCESS_KEY"),
        ),
    )
    logger.info("Using AWS TTS provider: %s", provider_settings.aws)
else:
    tts_settings = Text2SpeechSettings(
        default_provider="edge",
        max_parallel_requests=max_parallel_requests,
    )
    provider_settings = ProviderAccessSettings()
    logger.info("Using Edge TTS provider (as no AWS credentials found in env)")


@asynccontextmanager
async def _lifespan(server: fastmcp.FastMCP) -> AsyncIterator[dict[str, TTSManager]]:
    """FastMCP runs the first part at server start and the last part at server stop."""
    tts_manager = TTSManager(tts_settings, provider_settings)
    try:
        yield {"tts_manager": tts_manager}
    finally:
        await tts_manager.aclose()


mcp = create_ankify_server(lifespan=_lifespan)


async def _make_deck(
    entries: list[VocabEntry], deck_name: str, note_type: NoteType
) -> str:
    deck_file = await build_deck(
        entries,
        deck_name,
        note_type,
        get_context().lifespan_context["tts_manager"],
        decks_directory,
    )
    return deck_file.resolve().as_uri()


register_convert_tool(
    mcp,
    _make_deck,
    end_of_description=(
        "Returns:\n"
        "    File URI of the generated .apkg file. The file is in the folder `ankify` in\n"
        "    the user's Downloads folder. A warning can follow the URI."
    ),
)


async def _take_new_extension_input() -> str:
    # Reading files blocks the thread, so it gets its own thread.
    return await asyncio.to_thread(_read_new_extension_input)


def _read_new_extension_input() -> str:
    search = chrome_extension_files.find_extension_files()
    if search.directory is None:
        searched = "\n".join(f"- {folder}" for folder in search.searched)
        return (
            "No files of the Ankify Chrome extension found. Either the extension "
            "is not installed in Chrome, or it has not written its files yet. "
            f"Searched in:\n{searched}"
        )
    try:
        phrases = google_translate_saved.take_new_phrases(search.directory)
        texts = text_input.take_new_texts(search.directory)
    except (google_translate_saved.SnapshotError, text_input.TextInputError) as e:
        logger.error("%s", e)
        raise ValueError(str(e))
    return format_new_input(
        phrases, texts, phrases_place="snapshot file", texts_place="file"
    )


def register_local_only_tools(server: fastmcp.FastMCP) -> None:
    """Registers the tools that need the app user's own computer.

    They read the files of the Chrome extension and run the Anki desktop app.
    """
    register_extension_input_tool(
        server,
        _take_new_extension_input,
        description_of_empty_result=(
            "When there are no files of the extension at all, also the folders that\n"
            "    were searched."
        ),
    )

    @server.tool()
    def import_deck_into_Anki_desktop(
        deck_file: str = Field(
            description=(
                "The .apkg file returned by convert_TSV_to_Anki_deck, "
                "as a file URI or a path"
            )
        ),
    ) -> str:
        """
        Imports an .apkg deck file into the Anki desktop app and syncs it to AnkiWeb.

        Call this tool right after convert_TSV_to_Anki_deck, with the URI that tool
        returned.

        When Anki is closed, the deck is imported into the user's collection and
        synced to AnkiWeb without any action by the user. That takes a few seconds,
        and longer on the first call and after an update of Anki. When Anki is open,
        the deck file is handed to Anki, which shows its Import dialog, and the user
        must click Import there.

        Returns:
            A status text that says what happened and what the user must do, if
            anything. Repeat it to the user.
        """
        logger.info(
            "Received TOOL request: import_deck_into_Anki_desktop: %s", deck_file
        )
        path = _deck_file_from_argument(deck_file)
        try:
            profile = anki_desktop.find_profile()
        except anki_desktop.AnkiDesktopError as e:
            logger.error("%s", e)
            raise ValueError(
                "Automatic import into the Anki desktop app is not available on this "
                f"computer. {e} Import the deck file by hand."
            )
        return anki_desktop.deliver_deck(path, profile).message


def _deck_file_from_argument(deck_file: str) -> Path:
    """Accepts the file URI returned by convert_TSV_to_Anki_deck or a plain path."""
    value = deck_file.strip()
    if value.startswith("file://"):
        path = Path(url2pathname(urlparse(value).path))
    else:
        path = Path(value).expanduser()
    if path.suffix.lower() != ".apkg":
        raise ValueError(f"Not an Anki deck file (.apkg): {deck_file}")
    if not path.is_file():
        raise ValueError(f"Deck file not found: {path}")
    return path


register_local_only_tools(mcp)


if __name__ == "__main__":
    mcp.run(transport="stdio")
