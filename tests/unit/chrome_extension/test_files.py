from pathlib import Path

import pytest

from ankify.chrome_extension import files


@pytest.fixture
def folders(monkeypatch, tmp_path) -> list[Path]:
    """Two places where the folder `ankify` may be. Neither exists yet."""
    candidates = [tmp_path / "first" / "ankify", tmp_path / "second" / "ankify"]
    monkeypatch.setattr(files, "candidate_ankify_folders", lambda: iter(candidates))
    return candidates


def write_file(folder: Path, name: str) -> None:
    folder.mkdir(parents=True)
    (folder / name).write_text("{}", encoding="utf-8")


@pytest.mark.parametrize("name", ["text-input-1.json", "google-translate-1.json"])
def test_search_skips_folders_without_extension_files(folders, name):
    # A folder with decks only, as the server itself creates it.
    write_file(folders[0], "deck.apkg")
    write_file(folders[1], name)

    assert files.find_extension_files().directory == folders[1]


def test_search_lists_every_folder_when_nothing_is_found(folders):
    search = files.find_extension_files()

    assert search.directory is None
    assert search.searched == folders
