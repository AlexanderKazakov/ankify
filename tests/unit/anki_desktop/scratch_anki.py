"""Scratch Anki data folders for the tests. The real collection is never touched."""

import pickle
import sqlite3
from pathlib import Path


def make_collection_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("create table col(id integer primary key)")
    connection.execute("insert into col(id) values (1)")
    connection.commit()
    connection.close()


def make_preferences_file(path: Path, settings: dict[str, object]) -> None:
    """`settings` holds the settings by profile name, and `_global`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("create table profiles(name text primary key, data blob)")
    connection.executemany(
        "insert into profiles(name, data) values (?, ?)",
        [(name, pickle.dumps(value)) for name, value in settings.items()],
    )
    connection.commit()
    connection.close()
