"""Makes decks through an MCP client and reads the deck files."""

import json
import re
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from fastmcp import Client


def tsv_of(notes: int) -> str:
    """A vocabulary table with short texts, so a deck with speech costs little."""
    return "\n".join(f"dog {n}\tHund {n}\tEnglish\tGerman" for n in range(1, notes + 1))


async def convert(client: Client, tsv: str, deck_name: str = "Live test") -> str:
    """Returns the link to the deck file."""
    result = await client.call_tool(
        "convert_TSV_to_Anki_deck",
        {"tsv_vocabulary": tsv, "note_type": "basic", "deck_name": deck_name},
    )
    return result.data


def deck_link_in(text: str) -> str:
    """The one link to a deck file in a text, like a tool result."""
    [link] = set(re.findall(r"https?://[^\s\"'<>()\[\]]+\.apkg", text))
    return link


@dataclass
class DeckContent:
    # Each note is the list of its fields.
    notes: list[list[str]]
    # The name that the notes use for an audio file, and the bytes of the file.
    audio: dict[str, bytes]


def read_deck(deck_file_content: bytes) -> DeckContent:
    """Opens the .apkg file like Anki does: a ZIP with a database and media files."""
    with tempfile.TemporaryDirectory() as directory:
        deck_file = Path(directory) / "deck.apkg"
        deck_file.write_bytes(deck_file_content)
        with zipfile.ZipFile(deck_file) as apkg:
            apkg.extract("collection.anki2", directory)
            media_names: dict[str, str] = json.loads(apkg.read("media"))
            audio = {
                name: apkg.read(number_in_zip)
                for number_in_zip, name in media_names.items()
            }
        connection = sqlite3.connect(Path(directory) / "collection.anki2")
        try:
            rows = connection.execute("SELECT flds FROM notes ORDER BY id").fetchall()
        finally:
            connection.close()
    # Anki separates the fields of a note with this character.
    return DeckContent(notes=[row[0].split("\x1f") for row in rows], audio=audio)


def is_mp3(audio: bytes) -> bool:
    """An MP3 file starts with an ID3 tag or with the sync bits of an audio frame."""
    return audio[:3] == b"ID3" or (
        len(audio) > 1 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0
    )
