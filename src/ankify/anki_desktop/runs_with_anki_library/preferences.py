"""Reads Anki's preferences file `prefs21.db`. Standard library only.

The file holds one pickled dictionary per profile, plus `_global`. It also holds the
AnkiWeb sync key. The key must not get into a log, an error text or a tool result.
"""

import io
import pickle
import sqlite3
import unicodedata
from pathlib import Path

GLOBAL_SETTINGS = "_global"


class _AnyClass:
    """Stands in for every class while reading the pickle, for example Qt classes."""

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __setstate__(self, state) -> None:
        pass


class _ClassFreeUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str):
        return _AnyClass


def read_settings(preferences_file: Path, name: str) -> dict:
    """Returns the settings of one profile, or the global ones for `_global`.

    Raises LookupError, sqlite3.Error or pickle.UnpicklingError when that fails.
    """
    uri = f"{preferences_file.absolute().as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        rows = connection.execute(
            "select name, cast(data as blob) from profiles"
        ).fetchall()
    finally:
        connection.close()
    for row_name, data in rows:
        if _same_name(row_name, name):
            settings = _ClassFreeUnpickler(io.BytesIO(data)).load()
            if isinstance(settings, dict):
                return settings
    raise LookupError(f"No settings for the profile {name} in {preferences_file}")


def _same_name(one: str, other: str) -> bool:
    # The name of a profile folder can be a decomposed Unicode form of the profile name.
    return unicodedata.normalize("NFC", one) == unicodedata.normalize("NFC", other)
