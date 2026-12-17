import os
import sqlite3
from datetime import datetime

import pytest

from ankify.anki_desktop import profile as profile_module
from ankify.anki_desktop.errors import AnkiDesktopError
from ankify.anki_desktop.profile import collection_is_locked, find_profile
from ankify.anki_desktop.runs_with_anki_library.preferences import read_settings

from .scratch_anki import make_collection_file, make_preferences_file


def make_data_folder(folder, profiles=("User 1",), last="User 1", version=241100):
    for name in profiles:
        make_collection_file(folder / name / "collection.anki2")
    make_preferences_file(
        folder / "prefs21.db",
        {
            "_global": {
                "last_loaded_profile_name": last,
                "last_run_version": version,
            }
        },
    )
    return folder


def test_find_profile_with_one_profile(tmp_path):
    make_data_folder(tmp_path, last="Renamed")

    profile = find_profile([tmp_path / "missing", tmp_path])

    assert profile.name == "User 1"
    assert profile.collection == tmp_path / "User 1" / "collection.anki2"
    assert profile.preferences_file == tmp_path / "prefs21.db"
    assert profile.anki_version == "24.11"


def test_find_profile_prefers_the_last_loaded_profile(tmp_path):
    make_data_folder(tmp_path, profiles=("Alpha", "Beta"), last="Beta")

    assert find_profile([tmp_path]).name == "Beta"


def test_find_profile_fails_when_the_last_loaded_profile_is_unknown(tmp_path):
    make_data_folder(tmp_path, profiles=("Alpha", "Beta"), last="Gamma")

    with pytest.raises(AnkiDesktopError, match="Alpha, Beta"):
        find_profile([tmp_path])


def test_find_profile_prefers_the_installation_used_last(tmp_path):
    package = make_data_folder(tmp_path / "package", version=241100)
    flatpak = make_data_folder(tmp_path / "flatpak", version=261100)
    os.utime(package / "prefs21.db", (1000, 1000))
    os.utime(flatpak / "prefs21.db", (2000, 2000))

    assert find_profile([package, flatpak]).anki_version == "26.11"

    os.utime(package / "prefs21.db", (3000, 3000))

    assert find_profile([package, flatpak]).anki_version == "24.11"


def test_find_profile_lists_the_searched_folders_when_anki_is_missing(tmp_path):
    with pytest.raises(AnkiDesktopError) as error:
        find_profile([tmp_path / "one", tmp_path / "two"])

    assert str(tmp_path / "one") in str(error.value)
    assert str(tmp_path / "two") in str(error.value)


@pytest.mark.parametrize(
    ("number", "version"), [(231200, "23.12"), (250904, "25.09.4"), (261100, "26.11")]
)
def test_anki_version_is_read_from_the_preferences(tmp_path, number, version):
    make_data_folder(tmp_path, version=number)

    assert find_profile([tmp_path]).anki_version == version


@pytest.mark.parametrize("number", [None, 66, 231001])
def test_find_profile_rejects_an_old_anki(tmp_path, number):
    make_data_folder(tmp_path, version=number)

    with pytest.raises(AnkiDesktopError, match="too old"):
        find_profile([tmp_path])


def test_find_profile_fails_without_a_preferences_file(tmp_path):
    make_collection_file(tmp_path / "User 1" / "collection.anki2")

    with pytest.raises(AnkiDesktopError, match="prefs21.db"):
        find_profile([tmp_path])


def test_find_profile_asks_the_platform_for_the_folders(tmp_path, monkeypatch):
    make_data_folder(tmp_path)

    class FakePlatform:
        def anki_data_folders(self):
            return [tmp_path]

    monkeypatch.setattr(profile_module, "current_platform", FakePlatform)

    assert find_profile().name == "User 1"


def test_read_settings_does_not_need_the_classes_in_the_pickle(tmp_path):
    preferences_file = tmp_path / "prefs21.db"
    # Anki stores Qt objects there. Any class shows the same: it is not loaded.
    settings = {"syncKey": "secret", "geometry": datetime(2026, 1, 1)}
    make_preferences_file(preferences_file, {"User 1": settings})

    result = read_settings(preferences_file, "User 1")

    assert result["syncKey"] == "secret"
    assert not isinstance(result["geometry"], datetime)


def test_read_settings_finds_a_decomposed_profile_name(tmp_path):
    preferences_file = tmp_path / "prefs21.db"
    make_preferences_file(preferences_file, {"J\u00fcrgen": {"syncKey": "secret"}})

    assert read_settings(preferences_file, "Ju\u0308rgen") == {"syncKey": "secret"}
    with pytest.raises(LookupError, match="Someone"):
        read_settings(preferences_file, "Someone")


def test_collection_is_locked_while_anki_holds_it(tmp_path):
    # `#` and `%` have a meaning in the URI that opens the file.
    collection = tmp_path / "User #1 100%" / "collection.anki2"
    make_collection_file(collection)
    assert collection_is_locked(collection) is False

    holder = sqlite3.connect(collection)
    holder.execute("pragma locking_mode = exclusive")
    holder.execute("insert into col(id) values (2)")
    holder.commit()
    try:
        assert collection_is_locked(collection) is True
    finally:
        holder.close()

    assert collection_is_locked(collection) is False
    assert collection_is_locked(tmp_path / "missing.anki2") is False
