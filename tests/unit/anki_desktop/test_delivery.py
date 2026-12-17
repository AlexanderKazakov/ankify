import json
from pathlib import Path

import pytest

from ankify.anki_desktop import delivery
from ankify.anki_desktop.delivery import ImportOutcome, deliver_deck
from ankify.anki_desktop.errors import AnkiDesktopError
from ankify.anki_desktop.profile import AnkiProfile

# Script output
##########################################################################


def test_parse_import_output_uses_the_last_result_and_skips_other_lines():
    counts = {"new": 3, "updated": 1, "unchanged": 2, "conflicting": 0}
    output = "\n".join(
        [
            "blocked main thread for 278ms:",
            json.dumps({"status": "ok", **counts, "sync": {"status": "not_finished"}}),
            "42",
            json.dumps({"status": "ok", **counts, "sync": {"status": "synced"}}),
            "a last line of the library",
        ]
    )

    assert delivery.parse_import_output(output) == ImportOutcome(
        status="ok",
        new_notes=3,
        updated_notes=1,
        unchanged_notes=2,
        sync_status="synced",
    )


def test_parse_import_output_without_a_result_is_an_error():
    outcome = delivery.parse_import_output("blocked main thread for 278ms:\n")

    assert outcome.status == "error"
    assert "no result" in outcome.message


# Texts
##########################################################################


def test_import_summary_mentions_conflicts_only_when_present():
    plain = ImportOutcome(status="ok", new_notes=2, unchanged_notes=1)
    with_conflicts = ImportOutcome(status="ok", new_notes=2, conflicting_notes=1)

    assert delivery.import_summary(plain) == (
        "Imported into Anki: 2 new notes, 0 updated, 1 already present."
    )
    assert "1 notes were skipped" in delivery.import_summary(with_conflicts)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("synced", "Synced to AnkiWeb."),
        ("media_not_finished", "audio files are not all uploaded"),
        ("full_sync_required", "Upload to AnkiWeb"),
        ("not_signed_in", "not signed in to AnkiWeb"),
        ("signed_out", "sign in again"),
        ("turned_off", "automatic sync is turned off"),
        ("notes_not_accepted", "4 notes were not accepted"),
        ("not_finished", "sync the next time you open Anki"),
        ("error", "NetworkError: offline. The cards are in your Anki collection"),
    ],
)
def test_sync_summary(status, expected):
    message = "NetworkError: offline" if status == "error" else ""
    outcome = ImportOutcome(
        status="ok", sync_status=status, sync_message=message, unsynced_notes=4
    )

    assert expected in delivery.sync_summary(outcome)


# Delivery
##########################################################################


class FakePlatform:
    can_open = True
    opened: list[Path] = []

    def open_deck_in_anki(self, deck_file: Path) -> bool:
        self.opened.append(deck_file)
        return self.can_open


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    """Anki is closed, and nothing here starts a program."""
    platform = FakePlatform()
    platform.opened = []
    monkeypatch.setattr(delivery, "current_platform", lambda: platform)
    monkeypatch.setattr(delivery, "collection_is_locked", lambda collection: False)

    def no_import(deck_file, profile):
        raise AssertionError("no import expected")

    monkeypatch.setattr(delivery, "import_deck", no_import)
    return platform


@pytest.fixture
def deck(tmp_path) -> Path:
    return (tmp_path / "deck.apkg").resolve()


@pytest.fixture
def profile(tmp_path) -> AnkiProfile:
    return AnkiProfile(
        name="User 1",
        collection=tmp_path / "User 1" / "collection.anki2",
        preferences_file=tmp_path / "prefs21.db",
        anki_version="26.11",
    )


def set_outcome(monkeypatch, **fields) -> None:
    outcome = ImportOutcome(**fields)
    monkeypatch.setattr(delivery, "import_deck", lambda deck_file, profile: outcome)


def test_deliver_deck_imports_and_syncs(fakes, deck, profile, monkeypatch):
    set_outcome(
        monkeypatch, status="ok", new_notes=5, unchanged_notes=1, sync_status="synced"
    )

    result = deliver_deck(deck, profile)

    assert result.imported is True
    assert result.synced is True
    assert result.message == (
        "Imported into Anki: 5 new notes, 0 updated, 1 already present. "
        "Synced to AnkiWeb."
    )
    assert fakes.opened == []


def test_deliver_deck_reports_an_import_without_sync(fakes, deck, profile, monkeypatch):
    set_outcome(monkeypatch, status="ok", new_notes=1, sync_status="not_signed_in")

    result = deliver_deck(deck, profile)

    assert result.imported is True
    assert result.synced is False
    assert "1 new notes" in result.message
    assert "not signed in to AnkiWeb" in result.message


def test_deliver_deck_hands_the_file_to_an_open_anki(fakes, deck, profile, monkeypatch):
    # No library is needed: `import_deck` of the fixture fails the test when called.
    monkeypatch.setattr(delivery, "collection_is_locked", lambda collection: True)

    result = deliver_deck(deck, profile)

    assert result.imported is False
    assert "Click Import in the Anki window" in result.message
    assert fakes.opened == [deck]


def test_deliver_deck_hands_the_file_over_when_anki_was_opened_meanwhile(
    fakes, deck, profile, monkeypatch
):
    set_outcome(monkeypatch, status="collection_in_use", message="already open")

    result = deliver_deck(deck, profile)

    assert "Click Import in the Anki window" in result.message
    assert fakes.opened == [deck]


def test_deliver_deck_explains_when_the_file_cannot_be_handed_over(
    fakes, deck, profile, monkeypatch
):
    monkeypatch.setattr(delivery, "collection_is_locked", lambda collection: True)
    fakes.can_open = False

    result = deliver_deck(deck, profile)

    assert "File > Import" in result.message
    assert str(deck) in result.message


def test_deliver_deck_asks_the_user_to_resolve_a_full_sync(
    fakes, deck, profile, monkeypatch
):
    set_outcome(monkeypatch, status="full_sync_required")

    result = deliver_deck(deck, profile)

    assert result.imported is False
    assert "Nothing was imported" in result.message
    assert "import the deck again" in result.message


def test_deliver_deck_reports_an_import_error(fakes, deck, profile, monkeypatch):
    set_outcome(monkeypatch, status="error", message="disk full")

    result = deliver_deck(deck, profile)

    assert result.imported is False
    assert "disk full" in result.message
    assert "import it by hand" in result.message


def test_deliver_deck_never_raises(fakes, deck, profile, monkeypatch):
    def broken_import(deck_file, profile):
        raise AnkiDesktopError("cannot install the Anki library")

    monkeypatch.setattr(delivery, "import_deck", broken_import)

    result = deliver_deck(deck, profile)

    assert result.imported is False
    assert "cannot install the Anki library" in result.message
