"""The whole import with the real Anki library, against a sync server on this computer.

Uses scratch folders only. The real collection and AnkiWeb are never touched. The
Anki library contains the sync server. The library comes from PyPI, so the tests are
skipped without an internet connection.
"""

import platform
import socket
import sqlite3
import subprocess
import time
from pathlib import Path

import genanki
import pytest

from ankify.anki_desktop import delivery, library
from ankify.anki_desktop.delivery import deliver_deck
from ankify.anki_desktop.profile import find_profile
from ankify.platforms.base import child_environment

from .scratch_anki import make_preferences_file

# Creates a collection with one note. With an endpoint it also uploads the collection
# and prints the sync key. The sync server has one user.
CREATE_COLLECTION = """
import sys
from anki.collection import Collection

path, endpoint = sys.argv[1:3]
collection = Collection(path)
note = collection.new_note(collection.models.by_name("Basic"))
note["Front"] = "a note from before"
collection.add_note(note, 1)
if endpoint:
    auth = collection.sync_login("person", "password", endpoint)
    collection.close_for_full_sync()
    collection.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    collection.reopen(after_full_sync=True)
    print("sync key", auth.hkey)
collection.close()
"""

# A second computer that gets its collection from the server.
DOWNLOAD_COLLECTION = """
import sys
from anki.collection import Collection
from anki.sync import SyncAuth

path, endpoint, sync_key = sys.argv[1:4]
collection = Collection(path)
auth = SyncAuth(hkey=sync_key, endpoint=endpoint)
collection.close_for_full_sync()
collection.full_upload_or_download(auth=auth, server_usn=None, upload=False)
"""

HOLD_COLLECTION = """
import sys
from anki.collection import Collection

collection = Collection(sys.argv[1])
print("open", flush=True)
sys.stdin.read()
collection.close()
"""


def _version_number(version: str) -> int:
    year, month = version.split(".")
    return int(year) * 10_000 + int(month) * 100


def _glibc_is_older_than(major: int, minor: int) -> bool:
    name, version = platform.libc_ver()
    return name == "glibc" and tuple(map(int, version.split("."))) < (major, minor)


@pytest.fixture(
    scope="module",
    params=[
        "24.11",
        pytest.param(
            "26.11",
            marks=pytest.mark.skipif(
                _glibc_is_older_than(2, 35), reason="Anki 26.11 needs glibc 2.35"
            ),
        ),
    ],
)
def anki(request, tmp_path_factory):
    """The Anki version and an interpreter with its library, installed by ankify."""
    try:
        socket.create_connection(("pypi.org", 443), timeout=5).close()
    except OSError:
        pytest.skip("needs an internet connection")
    with pytest.MonkeyPatch.context() as monkeypatch:
        folder = tmp_path_factory.mktemp("anki-library")
        monkeypatch.setattr(library, "LIBRARY_FOLDER", folder)
        yield request.param, library.library_python(request.param)


def run_anki_script(python: Path, code: str, *arguments: object) -> str:
    completed = subprocess.run(
        [str(python), "-c", code, *(str(item) for item in arguments)],
        env=child_environment(),
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


@pytest.fixture
def sync_server(anki, tmp_path):
    """The address and the data folder of an empty sync server."""
    _, python = anki
    with socket.socket() as free_socket:
        free_socket.bind(("127.0.0.1", 0))
        port = free_socket.getsockname()[1]
    data_folder = tmp_path / "server"
    process = subprocess.Popen(
        [str(python), "-m", "anki.syncserver"],
        env={
            **child_environment(),
            "SYNC_USER1": "person:password",
            "SYNC_BASE": str(data_folder),
            "SYNC_HOST": "127.0.0.1",
            "SYNC_PORT": str(port),
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                assert process.poll() is None, "the sync server exited"
                assert time.monotonic() < deadline, "the sync server did not start"
                time.sleep(0.1)
        yield f"http://127.0.0.1:{port}/", data_folder
    finally:
        process.kill()
        process.wait(timeout=10)


class Computer:
    """A scratch Anki data folder with one profile."""

    def __init__(self, anki, folder: Path) -> None:
        self.version, self.python = anki
        self.folder = folder
        self.collection = folder / "User 1" / "collection.anki2"
        self.collection.parent.mkdir(parents=True)

    def write_preferences(self, **profile_settings) -> None:
        make_preferences_file(
            self.folder / "prefs21.db",
            {
                "_global": {
                    "last_loaded_profile_name": "User 1",
                    "last_run_version": _version_number(self.version),
                },
                "User 1": profile_settings,
            },
        )

    def create_collection(self, endpoint: str = "") -> str:
        """Returns the sync key when the collection was uploaded to the endpoint."""
        output = run_anki_script(
            self.python, CREATE_COLLECTION, self.collection, endpoint
        )
        return output.split()[-1] if endpoint else ""

    def deliver(self, deck: Path):
        return deliver_deck(deck, find_profile([self.folder]))

    def count_notes(self) -> int:
        return count(self.collection, "notes")


def count(database: Path, table: str) -> int:
    connection = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        return connection.execute(f"select count(*) from {table}").fetchone()[0]
    finally:
        connection.close()


@pytest.fixture
def computer(anki, tmp_path) -> Computer:
    return Computer(anki, tmp_path / "computer")


@pytest.fixture
def deck(tmp_path) -> Path:
    model = genanki.Model(
        1607392319,
        "Ankify test model",
        fields=[{"name": "Front"}, {"name": "Back"}],
        templates=[{"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{Back}}"}],
    )
    audio_file = tmp_path / "ankify_test.mp3"
    audio_file.write_bytes(b"not really audio")
    deck = genanki.Deck(2059400110, "Ankify test deck")
    for fields in (["one", "eins [sound:ankify_test.mp3]"], ["two", "zwei"]):
        deck.add_note(genanki.Note(model=model, fields=fields))
    package = genanki.Package(deck)
    package.media_files = [str(audio_file)]
    deck_file = tmp_path / "test.apkg"
    package.write_to_file(str(deck_file))
    return deck_file


def test_deck_is_imported_and_synced_with_its_audio(computer, sync_server, deck):
    endpoint, server_folder = sync_server
    sync_key = computer.create_collection(endpoint)
    computer.write_preferences(syncKey=sync_key, customSyncUrl=endpoint)

    first = computer.deliver(deck)
    second = computer.deliver(deck)

    assert first.message == (
        "Imported into Anki: 2 new notes, 0 updated, 0 already present. "
        "Synced to AnkiWeb."
    )
    assert first.synced is True
    assert second.message == (
        "Imported into Anki: 0 new notes, 0 updated, 2 already present. "
        "Synced to AnkiWeb."
    )
    assert computer.count_notes() == 3
    assert list((computer.collection.parent / "backups").glob("*.colpkg"))
    audio = b"not really audio"
    uploaded = [path for path in server_folder.rglob("*") if path.is_file()]
    assert any(audio in path.read_bytes() for path in uploaded)


def test_deck_imported_on_another_computer_makes_no_duplicates(
    anki, computer, sync_server, deck, tmp_path
):
    endpoint, _ = sync_server
    sync_key = computer.create_collection(endpoint)
    computer.write_preferences(syncKey=sync_key, customSyncUrl=endpoint)
    other_computer = Computer(anki, tmp_path / "other computer")
    other_computer.write_preferences(syncKey=sync_key, customSyncUrl=endpoint)
    run_anki_script(
        other_computer.python,
        DOWNLOAD_COLLECTION,
        other_computer.collection,
        endpoint,
        sync_key,
    )
    assert other_computer.count_notes() == 1

    assert "2 new notes" in computer.deliver(deck).message
    result = other_computer.deliver(deck)

    assert "0 new notes, 0 updated, 2 already present" in result.message
    assert result.synced is True
    assert other_computer.count_notes() == 3


def test_nothing_is_imported_when_a_full_sync_is_needed(computer, sync_server, deck):
    endpoint, _ = sync_server
    sync_key = computer.create_collection(endpoint)
    computer.write_preferences(syncKey=sync_key, customSyncUrl=endpoint)
    # What Anki writes after a change that needs a full sync, such as a new field.
    connection = sqlite3.connect(computer.collection)
    connection.execute("update col set scm = scm + 1, mod = mod + 1")
    connection.commit()
    connection.close()

    result = computer.deliver(deck)

    assert result.imported is False
    assert "AnkiWeb asks for a full sync" in result.message
    assert computer.count_notes() == 1


def test_deck_is_imported_when_the_sync_key_is_not_valid(computer, sync_server, deck):
    endpoint, _ = sync_server
    computer.create_collection(endpoint)
    computer.write_preferences(syncKey="not-the-key", customSyncUrl=endpoint)

    result = computer.deliver(deck)

    assert result.imported is True
    assert result.synced is False
    assert "sign in again" in result.message
    assert "not-the-key" not in result.message
    assert computer.count_notes() == 3


def test_deck_is_imported_when_the_server_does_not_answer(computer, deck):
    computer.create_collection()
    # Nothing listens on the discard port.
    computer.write_preferences(syncKey="key", customSyncUrl="http://127.0.0.1:9/")

    result = computer.deliver(deck)

    assert result.imported is True
    assert result.synced is False
    assert "Not synced to AnkiWeb" in result.message
    assert computer.count_notes() == 3


@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        ({}, "not signed in to AnkiWeb"),
        ({"syncKey": "key", "autoSync": False}, "automatic sync is turned off"),
    ],
)
def test_deck_is_imported_without_sync(computer, deck, settings, reason):
    computer.create_collection()
    computer.write_preferences(**settings)

    result = computer.deliver(deck)

    assert result.imported is True
    assert result.synced is False
    assert reason in result.message


def test_open_collection_gets_the_deck_handed_over(computer, deck, monkeypatch):
    computer.create_collection()
    computer.write_preferences()
    opened: list[Path] = []

    class FakePlatform:
        def open_deck_in_anki(self, deck_file: Path) -> bool:
            opened.append(deck_file)
            return True

    monkeypatch.setattr(delivery, "current_platform", FakePlatform)
    holder = subprocess.Popen(
        [str(computer.python), "-c", HOLD_COLLECTION, str(computer.collection)],
        env=child_environment(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        assert holder.stdout.readline().strip() == b"open"
        by_lock_check = computer.deliver(deck)
        # The same when Anki is opened between the check and the import.
        monkeypatch.setattr(delivery, "collection_is_locked", lambda collection: False)
        by_library = computer.deliver(deck)
    finally:
        holder.communicate(timeout=20)

    assert "Click Import in the Anki window" in by_lock_check.message
    assert by_library == by_lock_check
    assert opened == [deck.resolve(), deck.resolve()]
    assert computer.count_notes() == 1
