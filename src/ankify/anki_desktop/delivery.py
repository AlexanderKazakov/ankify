"""Imports a finished deck into the Anki desktop app and syncs it to AnkiWeb."""

import json
from dataclasses import dataclass
from pathlib import Path

from ..logging import get_logger
from ..platforms import current_platform
from .library import library_python, run_import_script
from .profile import AnkiProfile, collection_is_locked

logger = get_logger(__name__)

SYNCED = "synced"


@dataclass(frozen=True)
class ImportOutcome:
    """The result of the import script. See `runs_with_anki_library/import_and_sync.py`."""

    status: str
    """`ok`, `collection_in_use`, `full_sync_required` or `error`."""
    message: str = ""
    new_notes: int = 0
    updated_notes: int = 0
    unchanged_notes: int = 0
    """Notes already present with the same content."""
    conflicting_notes: int = 0
    """Notes already present with another note type. Anki skips them."""
    sync_status: str = ""
    sync_message: str = ""
    unsynced_notes: int = 0


@dataclass(frozen=True)
class DeliveryResult:
    imported: bool
    synced: bool
    message: str
    """Text for the AI client. It says what happened and what the app user must do."""


def deliver_deck(deck_file: Path, profile: AnkiProfile) -> DeliveryResult:
    """Imports the deck and syncs it. Never raises, the result says what happened."""
    deck_file = deck_file.resolve()
    try:
        # Checked first, because an open Anki needs no library and no internet.
        if collection_is_locked(profile.collection):
            return _hand_over_to_open_anki(deck_file)
        outcome = import_deck(deck_file, profile)
        if outcome.status == "collection_in_use":
            return _hand_over_to_open_anki(deck_file)
    except Exception as error:
        logger.error("Automatic import into Anki failed: %s", error)
        outcome = ImportOutcome(status="error", message=str(error))

    if outcome.status == "full_sync_required":
        return DeliveryResult(
            imported=False,
            synced=False,
            message=(
                "Nothing was imported, because AnkiWeb asks for a full sync. Open Anki, "
                "click Sync and choose which side to keep. Then close Anki and import "
                "the deck again."
            ),
        )
    if outcome.status != "ok":
        return DeliveryResult(
            imported=False,
            synced=False,
            message=(
                f"Automatic import into Anki failed: {outcome.message}. "
                "Open the deck file to import it by hand."
            ),
        )

    message = f"{import_summary(outcome)} {sync_summary(outcome)}"
    logger.info("%s", message)
    return DeliveryResult(
        imported=True, synced=outcome.sync_status == SYNCED, message=message
    )


def _hand_over_to_open_anki(deck_file: Path) -> DeliveryResult:
    logger.info("Anki is open. Handing the deck file to it.")
    if current_platform().open_deck_in_anki(deck_file):
        message = (
            "Anki is open, so the deck was handed to it. Click Import in the Anki "
            "window to finish. Anki syncs when you close it."
        )
    else:
        message = (
            "Anki is open, and the deck could not be handed to it. In Anki, choose "
            f"File > Import and select {deck_file}. Or close Anki and import the deck "
            "again."
        )
    return DeliveryResult(imported=False, synced=False, message=message)


def import_deck(deck_file: Path, profile: AnkiProfile) -> ImportOutcome:
    """Imports and syncs with Anki's own library. Needs Anki to be closed."""
    backup_folder = profile.collection.parent / "backups"
    backup_folder.mkdir(parents=True, exist_ok=True)
    output = run_import_script(
        library_python(profile.anki_version),
        [
            str(profile.collection),
            str(deck_file),
            str(backup_folder),
            str(profile.preferences_file),
            profile.name,
        ],
    )
    return parse_import_output(output)


def parse_import_output(output: str) -> ImportOutcome:
    """Reads the last JSON line. The Anki library prints other lines in between."""
    data = None
    for line in output.splitlines():
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict) and "status" in parsed:
            data = parsed
    if data is None:
        return ImportOutcome(status="error", message="the import script gave no result")
    sync = data.get("sync", {})
    return ImportOutcome(
        status=data["status"],
        message=data.get("message", ""),
        new_notes=data.get("new", 0),
        updated_notes=data.get("updated", 0),
        unchanged_notes=data.get("unchanged", 0),
        conflicting_notes=data.get("conflicting", 0),
        sync_status=sync.get("status", ""),
        sync_message=sync.get("message", ""),
        unsynced_notes=sync.get("unsynced_notes", 0),
    )


def import_summary(outcome: ImportOutcome) -> str:
    summary = (
        f"Imported into Anki: {outcome.new_notes} new notes, "
        f"{outcome.updated_notes} updated, {outcome.unchanged_notes} already present."
    )
    if outcome.conflicting_notes:
        summary += (
            f" {outcome.conflicting_notes} notes were skipped because they exist "
            "with another note type."
        )
    return summary


def sync_summary(outcome: ImportOutcome) -> str:
    status = outcome.sync_status
    if status == SYNCED:
        return "Synced to AnkiWeb."
    if status == "media_not_finished":
        return (
            "The notes are synced to AnkiWeb, but the audio files are not all uploaded "
            "yet. Open Anki once to finish."
        )
    if status == "full_sync_required":
        return (
            "Not synced: AnkiWeb asks for a full sync. Open Anki, click Sync and choose "
            "Upload to AnkiWeb. That keeps the new cards."
        )
    reasons = {
        "not_signed_in": (
            "this Anki profile is not signed in to AnkiWeb. To sync, open Anki, click "
            "Sync and sign in."
        ),
        "signed_out": (
            "AnkiWeb did not accept the sign-in of this Anki profile. Open Anki, click "
            "Sync and sign in again."
        ),
        "turned_off": (
            "the automatic sync is turned off in the Anki settings. Click Sync in Anki "
            "when you want to sync."
        ),
        "notes_not_accepted": (
            f"{outcome.unsynced_notes} notes were not accepted by AnkiWeb. Open Anki "
            "once to see the reason."
        ),
    }
    reason = reasons.get(
        status,
        (f"{outcome.sync_message}. " if outcome.sync_message else "")
        + "The cards are in your Anki collection and sync the next time you open Anki.",
    )
    return f"Not synced to AnkiWeb: {reason}"
