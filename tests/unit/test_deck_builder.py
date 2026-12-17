import sqlite3
import tempfile
import zipfile

import pytest

from ankify.deck_builder import build_deck, read_vocabulary

from .tts.fake_tts import FakeTTSClient, tts_manager_with


def test_read_vocabulary_rejects_a_table_without_valid_rows():
    for tsv in ("", "\n", "only\tthree\tcells"):
        with pytest.raises(ValueError, match="no valid row"):
            read_vocabulary(tsv)


def test_read_vocabulary_rejects_an_empty_side_and_names_the_note():
    with pytest.raises(ValueError, match="Note 2 has an empty side"):
        read_vocabulary("a\tb\tEnglish\tGerman\nc\t \tEnglish\tGerman")


async def test_build_deck_packages_notes_and_audio(monkeypatch, tmp_path):
    tts_manager = tts_manager_with(monkeypatch, FakeTTSClient())
    decks_directory = tmp_path / "Downloads" / "ankify"

    deck_file = await build_deck(
        read_vocabulary("Hello\tHallo\tEnglish\tGerman\ncat\tKatze\tEnglish\tGerman"),
        "My Deck: Über/..",
        "basic",
        tts_manager,
        decks_directory,
    )

    assert deck_file.parent == decks_directory
    assert deck_file.name.startswith("My_Deck_ber-")
    assert deck_file.suffix == ".apkg"
    with zipfile.ZipFile(deck_file) as apkg:
        # collection.anki2, the list of media files and 4 audio files
        assert len(apkg.namelist()) == 6
        apkg.extract("collection.anki2", tmp_path)
    connection = sqlite3.connect(tmp_path / "collection.anki2")
    assert connection.execute("SELECT count(*) FROM notes").fetchone() == (2,)
    connection.close()


async def test_build_deck_accepts_a_very_long_deck_name(monkeypatch, tmp_path):
    deck_file = await build_deck(
        read_vocabulary("Hello\tHallo\tEnglish\tGerman"),
        "x" * 1000,
        "basic",
        tts_manager_with(monkeypatch, FakeTTSClient()),
        tmp_path,
    )

    assert deck_file.is_file()


async def test_build_deck_leaves_no_temporary_files(monkeypatch, tmp_path):
    temporary_files = tmp_path / "tmp"
    temporary_files.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_files))

    await build_deck(
        read_vocabulary("Hello\tHallo\tEnglish\tGerman"),
        "Deck",
        "basic",
        tts_manager_with(monkeypatch, FakeTTSClient()),
        tmp_path / "decks",
    )

    assert list(temporary_files.iterdir()) == []
