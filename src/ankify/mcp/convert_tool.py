"""The tool convert_TSV_to_Anki_deck, for the local server and the public server."""

import inspect
from collections.abc import Awaitable, Callable

import fastmcp
from fastmcp.exceptions import ToolError
from fastmcp.utilities.logging import get_logger
from pydantic import Field

from ..deck_builder import read_vocabulary
from ..settings import NoteType
from ..tts.tts_manager import NoAudioError
from ..vocab_entry import VocabEntry

logger = get_logger(__name__)

# Gets the checked rows, the deck name and the note type. Builds the deck and returns
# the link to the deck file.
MakeDeck = Callable[[list[VocabEntry], str, NoteType], Awaitable[str]]


def register_convert_tool(
    server: fastmcp.FastMCP, make_deck: MakeDeck, end_of_description: str
) -> None:
    """Registers the tool. Each server describes its limits and its returned link."""

    async def convert_TSV_to_Anki_deck(
        tsv_vocabulary: str = Field(
            description="String with vocabulary table in TSV format"
        ),
        note_type: NoteType = Field(
            description="Type of Anki notes to create, exactly one of: basic_and_reversed or basic"
        ),
        deck_name: str = Field(
            max_length=200,
            description="Name of the Anki deck (it's not the file name, it's the deck name within Anki)",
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
        """
        logger.info(
            "Received TOOL request: convert_TSV_to_Anki_deck: note_type '%s', deck_name '%s'",
            note_type,
            deck_name,
        )
        try:
            entries = read_vocabulary(tsv_vocabulary)
            deck_link = await make_deck(entries, deck_name, note_type)
        except (ValueError, NoAudioError) as e:
            # The AI client can act on these errors, so it gets their text. The public
            # server hides the text of all other errors.
            logger.warning("No deck was created: %s", e)
            raise ToolError(str(e)) from e
        warning = _texts_without_audio_warning(entries)
        return f"{deck_link}\n\n{warning}" if warning else deck_link

    server.tool(
        convert_TSV_to_Anki_deck,
        description=(
            f"{inspect.getdoc(convert_TSV_to_Anki_deck)}\n\n{end_of_description}"
        ),
    )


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
