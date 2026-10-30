import pickle
import sqlite3
from pathlib import Path

import pytest

from ankify import anki_desktop as desktop


def make_collection_file(path: Path, unsynced_notes: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("create table col(id integer primary key)")
    connection.execute("insert into col(id) values (1)")
    connection.execute("create table notes(id integer primary key, usn integer)")
    for note_id in range(1, 4):
        usn = -1 if note_id <= unsynced_notes else 5
        connection.execute("insert into notes(id, usn) values (?, ?)", (note_id, usn))
    connection.commit()
    connection.close()


def make_preferences_file(path: Path, last_profile: str) -> None:
    connection = sqlite3.connect(path)
    connection.execute("create table profiles(name text primary key, data blob)")
    connection.execute(
        "insert into profiles(name, data) values (?, ?)",
        ("_global", pickle.dumps({"last_loaded_profile_name": last_profile})),
    )
    connection.commit()
    connection.close()


class FakeProcess:
    def __init__(self, exit_code: int | None = None) -> None:
        self.pid = 4242
        self.returncode = exit_code
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            raise __import__("subprocess").TimeoutExpired(cmd="anki", timeout=timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9


# Finding the profile
##########################################################################


def test_find_collection_with_one_profile(tmp_path):
    make_collection_file(tmp_path / "User 1" / "collection.anki2")

    assert desktop.find_collection(tmp_path) == tmp_path / "User 1" / "collection.anki2"


def test_find_collection_prefers_the_last_loaded_profile(tmp_path):
    make_collection_file(tmp_path / "Alpha" / "collection.anki2")
    make_collection_file(tmp_path / "Beta" / "collection.anki2")
    make_preferences_file(tmp_path / "prefs21.db", last_profile="Beta")

    assert desktop.find_collection(tmp_path) == tmp_path / "Beta" / "collection.anki2"


def test_find_collection_fails_with_several_profiles_and_no_preferences(tmp_path):
    make_collection_file(tmp_path / "Alpha" / "collection.anki2")
    make_collection_file(tmp_path / "Beta" / "collection.anki2")

    with pytest.raises(desktop.AnkiDesktopError, match="Alpha, Beta"):
        desktop.find_collection(tmp_path)


def test_find_collection_fails_without_profiles(tmp_path):
    with pytest.raises(desktop.AnkiDesktopError, match="No Anki profile"):
        desktop.find_collection(tmp_path)


def test_last_loaded_profile_name_is_none_for_missing_file(tmp_path):
    assert desktop.last_loaded_profile_name(tmp_path / "missing.db") is None


# Import script output
##########################################################################


def test_parse_import_output_reads_the_last_json_line():
    stdout = (
        'noise from an add-on\n{"status": "ok", "backup_written": true, "new": 3, '
        '"updated": 1, "duplicate": 2, "first_field_match": 1, "conflicting": 0}\n'
    )

    outcome = desktop.parse_import_output(stdout, "", 0)

    assert outcome.status == "ok"
    assert outcome.new_notes == 3
    assert outcome.updated_notes == 1
    assert outcome.unchanged_notes == 3
    assert outcome.conflicting_notes == 0
    assert outcome.backup_written is True


def test_parse_import_output_passes_collection_in_use_through():
    stdout = '{"status": "collection_in_use", "message": "Anki already open"}\n'

    outcome = desktop.parse_import_output(stdout, "", 0)

    assert outcome.status == "collection_in_use"
    assert outcome.message == "Anki already open"


def test_parse_import_output_reports_a_crashed_script():
    outcome = desktop.parse_import_output("", "Traceback\nModuleNotFoundError: anki", 1)

    assert outcome.status == "error"
    assert "exit code 1" in outcome.message
    assert "ModuleNotFoundError: anki" in outcome.message


def test_import_summary_mentions_conflicts_only_when_present():
    plain = desktop.ImportOutcome(
        status="ok", new_notes=2, updated_notes=0, unchanged_notes=1
    )
    with_conflicts = desktop.ImportOutcome(
        status="ok", new_notes=2, conflicting_notes=1
    )

    assert desktop.import_summary(plain) == (
        "Imported into Anki: 2 new notes, 0 updated, 1 already present."
    )
    assert "1 notes were skipped" in desktop.import_summary(with_conflicts)


# Collection state
##########################################################################


def test_collection_is_locked_while_another_connection_holds_an_exclusive_lock(
    tmp_path,
):
    collection = tmp_path / "collection.anki2"
    make_collection_file(collection)
    assert desktop.collection_is_locked(collection) is False

    holder = sqlite3.connect(collection)
    holder.execute("pragma locking_mode = exclusive")
    holder.execute("insert into col(id) values (2)")
    holder.commit()
    try:
        assert desktop.collection_is_locked(collection) is True
    finally:
        holder.close()

    assert desktop.collection_is_locked(collection) is False


def test_count_unsynced_notes(tmp_path):
    collection = tmp_path / "collection.anki2"
    make_collection_file(collection, unsynced_notes=2)

    assert desktop.count_unsynced_notes(collection) == 2


def test_anki_environment_does_not_inherit_python_settings(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    monkeypatch.setenv("VIRTUAL_ENV", "/venv")
    monkeypatch.setenv("HOME", "/Users/person")

    foreground = desktop.anki_environment(background=False)
    background = desktop.anki_environment(background=True)

    assert "PYTHONPATH" not in foreground
    assert "VIRTUAL_ENV" not in foreground
    assert foreground["HOME"] == "/Users/person"
    assert "QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM" not in foreground
    assert background["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] == "1"


# Sync sequence
##########################################################################


@pytest.fixture
def sync_fakes(monkeypatch, tmp_path):
    collection = tmp_path / "collection.anki2"
    make_collection_file(collection)
    process = FakeProcess()
    calls: list[str] = []

    monkeypatch.setattr(desktop, "anki_is_running", lambda: False)
    monkeypatch.setattr(desktop, "start_background_anki", lambda: process)
    monkeypatch.setattr(
        desktop, "wait_until_collection_locked", lambda col, proc, timeout: True
    )

    def fake_quit(proc, timeout):
        calls.append("quit")
        proc.returncode = 0
        return True

    monkeypatch.setattr(desktop, "quit_anki", fake_quit)
    monkeypatch.setattr(desktop, "stop_process", lambda proc: calls.append("stop"))
    return collection, process, calls


def test_sync_with_anki_reports_success(sync_fakes):
    collection, _, calls = sync_fakes

    outcome = desktop.sync_with_anki(collection)

    assert outcome.synced is True
    assert outcome.message == "Synced to AnkiWeb."
    assert calls == ["quit", "stop"]


def test_sync_with_anki_reports_notes_left_unsynced(sync_fakes, monkeypatch):
    collection, _, _ = sync_fakes
    monkeypatch.setattr(desktop, "count_unsynced_notes", lambda col: 4)

    outcome = desktop.sync_with_anki(collection)

    assert outcome.synced is False
    assert outcome.unsynced_notes == 4
    assert "4 notes were not accepted by AnkiWeb" in outcome.message


def test_sync_with_anki_gives_up_when_the_profile_never_loads(sync_fakes, monkeypatch):
    collection, _, calls = sync_fakes
    monkeypatch.setattr(
        desktop, "wait_until_collection_locked", lambda col, proc, timeout: False
    )

    outcome = desktop.sync_with_anki(collection)

    assert outcome.synced is False
    assert "did not open the collection" in outcome.message
    assert calls == ["stop"]


def test_sync_with_anki_reports_a_quit_that_did_not_finish(sync_fakes, monkeypatch):
    collection, _, calls = sync_fakes
    monkeypatch.setattr(desktop, "quit_anki", lambda proc, timeout: False)

    outcome = desktop.sync_with_anki(collection)

    assert outcome.synced is False
    assert "was stopped" in outcome.message
    assert calls == ["stop"]


def test_sync_with_anki_is_skipped_while_anki_runs(sync_fakes, monkeypatch):
    collection, _, calls = sync_fakes
    monkeypatch.setattr(desktop, "anki_is_running", lambda: True)

    outcome = desktop.sync_with_anki(collection)

    assert outcome.synced is False
    assert "already running" in outcome.message
    assert calls == []


def test_wait_until_collection_locked_stops_when_anki_exits_early(tmp_path):
    collection = tmp_path / "collection.anki2"
    make_collection_file(collection)

    assert (
        desktop.wait_until_collection_locked(collection, FakeProcess(exit_code=1), 5)
        is False
    )


def test_stop_process_kills_after_terminate_fails(monkeypatch):
    process = FakeProcess()
    original_terminate = process.terminate

    def terminate_without_effect():
        original_terminate()
        process.returncode = None

    process.terminate = terminate_without_effect
    monkeypatch.setattr(desktop, "KILL_TIMEOUT_S", 0.01)

    desktop.stop_process(process)

    assert process.terminated is True
    assert process.killed is True


# Delivery
##########################################################################


@pytest.fixture
def delivery_fakes(monkeypatch, tmp_path):
    collection = tmp_path / "collection.anki2"
    make_collection_file(collection)
    opened: list[Path] = []
    monkeypatch.setattr(desktop, "find_collection", lambda: collection)
    monkeypatch.setattr(desktop, "open_in_anki", lambda deck: opened.append(deck))
    monkeypatch.setattr(
        desktop,
        "sync_with_anki",
        lambda col: desktop.SyncOutcome(synced=True, message="Synced to AnkiWeb."),
    )
    return tmp_path / "deck.apkg", opened


def test_deliver_deck_imports_and_syncs(delivery_fakes, monkeypatch):
    deck, opened = delivery_fakes
    monkeypatch.setattr(
        desktop,
        "import_deck",
        lambda d, col: desktop.ImportOutcome(
            status="ok", new_notes=5, unchanged_notes=1
        ),
    )

    result = desktop.deliver_deck(deck)

    assert result.imported is True
    assert result.synced is True
    assert result.message == (
        "Imported into Anki: 5 new notes, 0 updated, 1 already present. Synced to AnkiWeb."
    )
    assert opened == []


def test_deliver_deck_hands_the_file_to_a_running_anki(delivery_fakes, monkeypatch):
    deck, opened = delivery_fakes
    monkeypatch.setattr(
        desktop,
        "import_deck",
        lambda d, col: desktop.ImportOutcome(
            status="collection_in_use", message="open"
        ),
    )

    result = desktop.deliver_deck(deck)

    assert result.imported is False
    assert "Click Import in the Anki window" in result.message
    assert opened == [deck]


def test_deliver_deck_reports_an_import_error(delivery_fakes, monkeypatch):
    deck, opened = delivery_fakes
    monkeypatch.setattr(
        desktop,
        "import_deck",
        lambda d, col: desktop.ImportOutcome(status="error", message="disk full"),
    )

    result = desktop.deliver_deck(deck)

    assert result.imported is False
    assert "disk full" in result.message
    assert "import it by hand" in result.message
    assert opened == []


def test_deliver_deck_reports_an_unconfirmed_sync(delivery_fakes, monkeypatch):
    deck, _ = delivery_fakes
    monkeypatch.setattr(
        desktop,
        "import_deck",
        lambda d, col: desktop.ImportOutcome(status="ok", new_notes=1),
    )
    monkeypatch.setattr(
        desktop,
        "sync_with_anki",
        lambda col: desktop.SyncOutcome(synced=False, message="Anki did not finish."),
    )

    result = desktop.deliver_deck(deck)

    assert result.imported is True
    assert result.synced is False
    assert "Sync to AnkiWeb not confirmed: Anki did not finish." in result.message
    assert "sync the next time you open Anki" in result.message


def test_deliver_deck_never_raises(delivery_fakes, monkeypatch):
    deck, _ = delivery_fakes

    def broken_find_collection():
        raise desktop.AnkiDesktopError("no profile")

    monkeypatch.setattr(desktop, "find_collection", broken_find_collection)

    result = desktop.deliver_deck(deck)

    assert result.imported is False
    assert "no profile" in result.message


# Real import with Anki's own interpreter, only where Anki is installed
##########################################################################


@pytest.mark.skipif(
    not desktop.ANKI_PYTHON.exists(), reason="Anki launcher install not found"
)
def test_import_deck_with_the_installed_anki(tmp_path):
    import genanki

    model = genanki.Model(
        1607392319,
        "Ankify test model",
        fields=[{"name": "Front"}, {"name": "Back"}],
        templates=[{"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{Back}}"}],
    )
    deck = genanki.Deck(2059400110, "Ankify test deck")
    for front, back in (("one", "eins"), ("two", "zwei")):
        deck.add_note(
            genanki.Note(
                model=model, fields=[front, back], guid=genanki.guid_for(front, back)
            )
        )
    deck_file = tmp_path / "test.apkg"
    genanki.Package(deck).write_to_file(str(deck_file))
    collection = tmp_path / "profile" / "collection.anki2"
    collection.parent.mkdir()

    first = desktop.import_deck(deck_file, collection)
    second = desktop.import_deck(deck_file, collection)

    assert first.status == "ok", first.message
    assert first.new_notes == 2
    assert first.backup_written is True
    assert (collection.parent / "backups").exists()
    assert second.status == "ok", second.message
    assert second.new_notes == 0
    assert second.unchanged_notes == 2
    assert desktop.count_unsynced_notes(collection) == 2
