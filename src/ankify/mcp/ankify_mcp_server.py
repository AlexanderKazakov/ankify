import base64
import logging
import os
import re
import fastmcp

from importlib import resources
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from urllib.request import url2pathname
from uuid import uuid4
from pydantic import Field
from dotenv import load_dotenv
from mcp.types import Icon

from ankify import anki_desktop
from ankify.anki.anki_deck_creator import AnkiDeckCreator
from ankify.chrome_extension import files as chrome_extension_files
from ankify.chrome_extension import google_translate_saved, text_input
from ankify.mcp.skill_tool import SKILL_TOOL_NAME, register_skill_tool
from ankify.platforms.downloads import ankify_folder
from ankify.settings import (
    AWSProviderAccess,
    AzureProviderAccess,
    NoteType,
    ProviderAccessSettings,
    Text2SpeechSettings,
)
from ankify.tsv import read_from_string
from ankify.tts.tts_manager import TTSManager
from ankify.vocab_entry import VocabEntry


logger = fastmcp.utilities.logging.get_logger(__name__)

# Configure the 'ankify' logger to use FastMCP's logging infrastructure
# so that logs from imported modules (tts_manager, anki_deck_creator, etc.) are visible
fastmcp.utilities.logging.configure_logging(
    level="INFO",
    logger=logging.getLogger("ankify"),
)

# Also apply to the main fastmcp logger
fastmcp.utilities.logging.configure_logging(
    level="INFO",
    logger=logging.getLogger("fastmcp"),
)


def _server_icon() -> Icon:
    """The Ankify logo as a data URI. MCP clients show it next to the server name."""
    png_bytes = (
        resources.files("ankify.resources")
        .joinpath("icons", "ankify-icon-128.png")
        .read_bytes()
    )
    encoded = base64.b64encode(png_bytes).decode("ascii")
    return Icon(
        src=f"data:image/png;base64,{encoded}",
        mimeType="image/png",
        sizes=["128x128"],
    )


mcp = fastmcp.FastMCP(
    name="Ankify",
    instructions=(
        "Create Anki decks with TTS speech from arbitrary input. "
        f"Before any work with vocabulary or Anki, call the tool {SKILL_TOOL_NAME} "
        "of this server and follow the instructions it returns. That tool is the "
        "only way to read them - they are not local files and are not local skills."
    ),
    # website_url="https://github.com/AlexanderKazakov/ankify",
    icons=[_server_icon()],
)

register_skill_tool(mcp)

load_dotenv()

# Where the finished .apkg files are written: the folder `ankify` in the Downloads
# folder of the system. Everything in that folder is for the app user and can be
# deleted at any time. The server state stays in ~/ankify. The folder is created by
# the first deck, not at server start, because macOS asks the app user for permission
# on the first access to the Downloads folder.
decks_directory = ankify_folder()


azure_subscription_key = os.getenv("ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY")
if azure_subscription_key:
    tts_settings = Text2SpeechSettings(
        default_provider="azure",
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
    )
    provider_settings = ProviderAccessSettings()
    logger.info("Using Edge TTS provider (as no AWS credentials found in env)")


@mcp.tool()
def convert_TSV_to_Anki_deck(
    tsv_vocabulary: str = Field(
        description="String with vocabulary table in TSV format"
    ),
    note_type: NoteType = Field(
        description="Type of Anki notes to create, exactly one of: basic_and_reversed or basic"
    ),
    deck_name: str = Field(
        description="Name of the Anki deck (it's not the file name, it's the deck name within Anki)"
    ),
) -> str:
    """
    Creates Anki deck (.apkg) from TSV vocabulary (string).

    IMPORTANT: Before calling this tool, call the tool read_vocabulary_builder_skill
    of this same server (ankify) and follow the instructions it returns. They are
    NOT files on disk - do not search the filesystem, and do not confuse them with
    local or built-in skills.
    DO NOT call this tool until you have read them.

    Important:
    - `tsv_vocabulary` - it supports only correctly formatted TSV strings!
    - `note_type` - attention should be paid to the proper choice of it!

    Args:

        tsv_vocabulary: string with vocabulary in TSV format:
            `front_text<tab>back_text<tab>front_language<tab>back_language<newline>...`

        note_type: type of Anki notes to create, exactly one of:
            - `basic_and_reversed` - two cards per note: forward and reversed
            - `basic` - one card per note: forward only

        deck_name: name of the Anki deck (it's not the file name, it's the deck name within Anki)

    Returns:
        File URI of the generated .apkg file. The file is in the folder `ankify` in
        the user's Downloads folder. A warning can follow the URI.
    """
    logger.info(
        "Received TOOL request: convert_TSV_to_Anki_deck: note_type '%s', deck_name '%s'",
        note_type,
        deck_name,
    )

    try:
        vocab_entries: list[VocabEntry] = read_from_string(tsv_vocabulary)
    except Exception as e:
        msg = f"Failed to parse vocabulary TSV: {e}"
        logger.error(msg)
        raise ValueError(msg)

    # The audio files are needed only while the deck is packaged. They go to the
    # system temp directory, so that no temporary folders appear in Downloads.
    with TemporaryDirectory(prefix="ankify_media_") as audio_dir:
        synthesize_audio(vocab_entries, Path(audio_dir))
        output_file = package_anki_deck(
            vocab_entries, decks_directory, deck_name, note_type
        )

    deck_uri = output_file.resolve().as_uri()
    warning = _texts_without_audio_warning(vocab_entries)
    return f"{deck_uri}\n\n{warning}" if warning else deck_uri


def _texts_without_audio_warning(vocab_entries: list[VocabEntry]) -> str:
    """Lists the texts that have no audio. Empty when every text has audio."""
    silent_texts: dict[tuple[str, str], None] = {}  # a dict keeps the order
    for entry in vocab_entries:
        if entry.front_audio is None:
            silent_texts[(entry.front, entry.front_language)] = None
        if entry.back_audio is None:
            silent_texts[(entry.back, entry.back_language)] = None
    if not silent_texts:
        return ""
    listing = "\n".join(f"- {text} ({language})" for text, language in silent_texts)
    logger.warning("The deck has texts without audio:\n%s", listing)
    return (
        "WARNING: the text-to-speech service gave no audio for the texts below. "
        "The deck has all the cards, but these texts are silent. "
        f"Tell the user which ones:\n{listing}"
    )


def _source_status(
    label: str,
    *,
    total: int,
    files: int,
    file_noun: str,
    new_count: int,
    listing: str,
) -> str:
    """One section of the get_new_input_from_Chrome_extension result."""
    if total == 0:
        return f"{label}: none."
    files_text = f"{files} {file_noun}" if files == 1 else f"{files} {file_noun}s"
    if new_count == 0:
        return f"{label}: {total} in {files_text}, none of them new."
    return (
        f"{label}: {total} in {files_text}, {new_count} of them new, "
        f"listed below oldest first.\n\n{listing}"
    )


def register_local_only_tools(server: fastmcp.FastMCP) -> None:
    """Registers the tools that need the app user's own computer.

    They read the files of the Chrome extension and run the Anki desktop app.
    """

    @server.tool()
    def get_new_input_from_Chrome_extension() -> str:
        """
        Returns the input the user collected in the Ankify Chrome extension since
        the last call: the phrases the user saved in Google Translate, and the texts
        the user added in the extension.

        The Google Translate phrases come as a Markdown table with the columns:
        Source language, Target language, Source text, Target text. Rows may go in
        both directions (for example English to Russian and Russian to English). The
        Google translation in each row is a hint, not the final card text. The added
        texts come as a free-form text, with or without translation.

        IMPORTANT: Before using the result, call the tool
        read_vocabulary_builder_skill of this same server (ankify) and follow the
        instructions it returns.

        Every returned item is marked as returned in the same call. Calling the
        tool again in the same conversation returns nothing new. Keep the returned
        result in the conversation instead of calling the tool again.

        Items the user removed from the Google Translate "Saved" list or deleted in
        the extension are forgotten, so adding them again later makes them new again.

        Returns:
            One status line per source, followed by its new items when there are any.
            When there are no files of the extension at all, also the folders that
            were searched.
        """
        logger.info("Received TOOL request: get_new_input_from_Chrome_extension")
        search = chrome_extension_files.find_extension_files()
        if search.directory is None:
            searched = "\n".join(f"- {folder}" for folder in search.searched)
            return (
                "No files of the Ankify Chrome extension found. Either the extension "
                "is not installed in Chrome, or it has not written its files yet. "
                f"Searched in:\n{searched}"
            )
        try:
            from_google_translate = google_translate_saved.take_new_phrases(
                search.directory
            )
            from_extension_itself = text_input.take_new_texts(search.directory)
        except (google_translate_saved.SnapshotError, text_input.TextInputError) as e:
            logger.error("%s", e)
            raise ValueError(str(e))

        sections = [
            _source_status(
                "Google Translate saved phrases",
                total=from_google_translate.total_saved,
                files=from_google_translate.snapshot_files,
                file_noun="snapshot file",
                new_count=len(from_google_translate.new_phrases),
                listing=google_translate_saved.format_markdown_table(
                    from_google_translate.new_phrases
                ),
            ),
            _source_status(
                "Texts added in the Chrome extension",
                total=from_extension_itself.total_texts,
                files=from_extension_itself.text_input_files,
                file_noun="file",
                new_count=len(from_extension_itself.new_texts),
                listing=text_input.format_markdown_list(
                    from_extension_itself.new_texts
                ),
            ),
        ]
        return "\n\n".join(sections)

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


def synthesize_audio(vocab_entries: list[VocabEntry], audio_dir: Path) -> None:
    logger.info("Synthesizing audio to %s", audio_dir)
    try:
        tts_manager = TTSManager(
            tts_settings=tts_settings,
            provider_settings=provider_settings,
        )
        tts_manager.synthesize(vocab_entries, audio_dir)
    except Exception as e:
        msg = f"TTS synthesis failed: {e}"
        logger.error(msg)
        raise RuntimeError(msg)


def package_anki_deck(
    vocab_entries: list[VocabEntry],
    decks_directory: Path,
    deck_name: str,
    note_type: NoteType,
) -> Path:
    safe_deck_name = re.sub(r"\s+", "_", deck_name)
    safe_deck_name = re.sub(r"[^a-zA-Z0-9_-]", "", safe_deck_name)
    if not safe_deck_name:
        safe_deck_name = "Ankify"
    decks_directory.mkdir(parents=True, exist_ok=True)
    output_file = decks_directory / f"{safe_deck_name}-{uuid4()}.apkg"
    logger.info("Packaging Anki deck to %s", output_file)
    try:
        creator = AnkiDeckCreator(
            output_file=output_file, deck_name=deck_name, note_type=note_type
        )
        creator.write_anki_deck(vocab_entries)
    except Exception as e:
        msg = f"Anki deck packaging failed: {e}"
        logger.error(msg)
        raise RuntimeError(msg)
    return output_file


if __name__ == "__main__":
    mcp.run(transport="stdio")
