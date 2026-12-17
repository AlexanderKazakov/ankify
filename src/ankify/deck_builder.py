"""Builds an Anki deck file from a vocabulary table: check, audio, packaging."""

import asyncio
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .anki.anki_deck_creator import AnkiDeckCreator
from .logging import get_logger
from .settings import NoteType
from .tsv import read_from_string
from .tts.tts_manager import TTSManager
from .vocab_entry import VocabEntry

logger = get_logger("ankify.deck_builder")


def read_vocabulary(tsv_vocabulary: str) -> list[VocabEntry]:
    """Raises ValueError when a deck cannot be made from this table."""
    entries = read_from_string(tsv_vocabulary)
    if not entries:
        raise ValueError(
            "The TSV vocabulary has no valid row. Every row needs exactly 4 cells "
            "separated by tabs: front, back, front language, back language."
        )
    for number, entry in enumerate(entries, start=1):
        if not entry.front.strip() or not entry.back.strip():
            raise ValueError(
                f"Note {number} has an empty side: "
                f"front '{entry.front}', back '{entry.back}'."
            )
    return entries


async def build_deck(
    entries: list[VocabEntry],
    deck_name: str,
    note_type: NoteType,
    tts_manager: TTSManager,
    decks_directory: Path,
) -> Path:
    """Returns the path of the new .apkg file in `decks_directory`."""
    # The audio files are needed only while the deck is packaged. They go to the
    # system temp directory, so that no temporary folders appear in Downloads.
    with TemporaryDirectory(prefix="ankify_media_") as audio_dir:
        await tts_manager.synthesize(entries, Path(audio_dir))
        # The packaging blocks the thread, so it gets its own thread.
        return await asyncio.to_thread(
            package_anki_deck, entries, decks_directory, deck_name, note_type
        )


def package_anki_deck(
    entries: list[VocabEntry],
    decks_directory: Path,
    deck_name: str,
    note_type: NoteType,
) -> Path:
    safe_deck_name = re.sub(r"\s+", "_", deck_name)
    safe_deck_name = re.sub(r"[^a-zA-Z0-9_-]", "", safe_deck_name)
    # A file name may have at most 255 characters.
    safe_deck_name = safe_deck_name[:100] or "Ankify"
    decks_directory.mkdir(parents=True, exist_ok=True)
    output_file = decks_directory / f"{safe_deck_name}-{uuid4()}.apkg"
    # The file name is not logged: on the public server it gives access to the deck.
    logger.info("Packaging Anki deck with %d notes", len(entries))
    AnkiDeckCreator(
        output_file=output_file, deck_name=deck_name, note_type=note_type
    ).write_anki_deck(entries)
    return output_file
