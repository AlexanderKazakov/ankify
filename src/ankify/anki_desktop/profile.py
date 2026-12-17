"""Finds the Anki profile of the app user and the version of the installed Anki."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..logging import get_logger
from ..platforms import current_platform
from .errors import AnkiDesktopError
from .runs_with_anki_library.preferences import GLOBAL_SETTINGS, read_settings

logger = get_logger(__name__)

PREFERENCES_FILE_NAME = "prefs21.db"
COLLECTION_FILE_NAME = "collection.anki2"

# The first version whose library has the import call with options. 23.12 is 231200.
OLDEST_SUPPORTED_VERSION = 231200


@dataclass(frozen=True)
class AnkiProfile:
    name: str
    collection: Path
    preferences_file: Path
    anki_version: str
    """The Anki version that used the profile last, for example `26.11`."""


def find_profile(data_folders: list[Path] | None = None) -> AnkiProfile:
    """Returns the profile to import into. Raises AnkiDesktopError when there is none.

    With several Anki installations it is the one used last. With several profiles
    it is the profile Anki loaded last.
    """
    if data_folders is None:
        data_folders = current_platform().anki_data_folders()
    used_folders = [folder for folder in data_folders if _collections(folder)]
    if not used_folders:
        searched = ", ".join(str(folder) for folder in data_folders)
        raise AnkiDesktopError(
            f"No Anki profile found. Looked in: {searched}. "
            "Anki must be installed and opened at least once."
        )
    data_folder = max(used_folders, key=_last_used)
    preferences_file = data_folder / PREFERENCES_FILE_NAME
    try:
        settings = read_settings(preferences_file, GLOBAL_SETTINGS)
    except Exception as error:
        raise AnkiDesktopError(
            f"Cannot read the Anki settings in {preferences_file}: {error}."
        ) from error
    collection = _last_loaded_collection(
        _collections(data_folder), settings.get("last_loaded_profile_name")
    )
    return AnkiProfile(
        name=collection.parent.name,
        collection=collection,
        preferences_file=preferences_file,
        anki_version=_supported_version(settings.get("last_run_version")),
    )


def _collections(data_folder: Path) -> list[Path]:
    return sorted(data_folder.glob(f"*/{COLLECTION_FILE_NAME}"))


def _last_used(data_folder: Path) -> float:
    try:
        return (data_folder / PREFERENCES_FILE_NAME).stat().st_mtime
    except OSError:
        return 0.0


def _last_loaded_collection(collections: list[Path], last_profile: object) -> Path:
    if len(collections) == 1:
        return collections[0]
    for collection in collections:
        if collection.parent.name == last_profile:
            return collection
    names = ", ".join(collection.parent.name for collection in collections)
    raise AnkiDesktopError(
        f"Several Anki profiles found ({names}) and the last used one is unknown. "
        "Open the right profile in Anki once and close Anki."
    )


def _supported_version(number: object) -> str:
    """Anki saves its version as a number: 26.11 is 261100, and 25.09.4 is 250904."""
    if not isinstance(number, int) or number < OLDEST_SUPPORTED_VERSION:
        raise AnkiDesktopError(
            "The installed Anki is too old. The automatic import needs Anki 23.12 or "
            "later."
        )
    year, month, patch = number // 10_000, number // 100 % 100, number % 100
    version = f"{year:02}.{month:02}"
    return f"{version}.{patch}" if patch else version


def collection_is_locked(collection: Path) -> bool:
    """True while Anki is open. Anki holds an exclusive lock on its collection."""
    uri = f"{collection.absolute().as_uri()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=0.2)
        try:
            connection.execute("select 1 from col").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        if "locked" in str(error):
            return True
        # The Anki library opens the collection next and reports what is wrong.
        logger.warning("Cannot check the lock of %s: %s", collection, error)
    return False
