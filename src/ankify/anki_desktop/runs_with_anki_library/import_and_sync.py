"""Imports a deck into an Anki collection and syncs the collection to AnkiWeb.

Runs as a script with Anki's own library, in the version of the installed Anki. Anki
must be closed. While Anki is open, it holds an exclusive lock on the collection.

Arguments: collection file, deck file, backup folder, preferences file, profile name.

Prints JSON lines. The last one is the result. The result is printed first when the
import is done, and again when the sync is done, so the import result is not lost
when the sync takes too long. The Anki library prints its own lines in between.

The steps:
1. Write a backup into Anki's backup folder.
2. Sync, so notes that were added on another computer are here before the import.
   When AnkiWeb asks for a full sync, stop: the user must decide in Anki which side
   to keep, and a download would delete the notes imported here.
3. Import the deck with the same call Anki's Import dialog uses, and with the
   options the user last chose there.
4. Sync again, now with the media files.
"""

import json
import sys
import time
from pathlib import Path

from anki.collection import Collection, ImportAnkiPackageRequest
from anki.errors import SyncError, SyncErrorKind
from anki.sync import SyncAuth

from preferences import read_settings

MEDIA_TIMEOUT_S = 120.0
MEDIA_POLL_INTERVAL_S = 0.1
DEFAULT_NETWORK_TIMEOUT_S = 60


def main(arguments: list[str]) -> None:
    collection_file, deck_file, backup_folder, preferences_file, profile = arguments
    try:
        collection = Collection(collection_file)
    except Exception as error:
        in_use = "already open" in str(error)
        report(
            {
                "status": "collection_in_use" if in_use else "error",
                "message": describe(error),
            }
        )
        return
    try:
        settings = read_settings(Path(preferences_file), profile)
        result = import_and_sync(collection, deck_file, backup_folder, settings)
    except Exception as error:
        result = {"status": "error", "message": describe(error)}
    finally:
        collection.close()
    report(result)


def import_and_sync(
    collection: Collection, deck_file: str, backup_folder: str, settings: dict
) -> dict:
    collection.create_backup(
        backup_folder=backup_folder, force=True, wait_for_completion=True
    )

    auth = None
    if not settings.get("syncKey"):
        sync_result = {"status": "not_signed_in"}
    elif not settings.get("autoSync", True):
        sync_result = {"status": "turned_off"}
    else:
        auth = SyncAuth(
            hkey=settings["syncKey"],
            endpoint=settings.get("currentSyncUrl") or settings.get("customSyncUrl"),
            io_timeout_secs=settings.get("networkTimeout") or DEFAULT_NETWORK_TIMEOUT_S,
        )
        sync_result = sync(collection, auth, with_media=False)
        if sync_result["status"] == "full_sync_required":
            return {"status": "full_sync_required"}

    result = {"status": "ok", **import_deck(collection, deck_file)}
    if sync_result["status"] != "synced":
        return {**result, "sync": sync_result}

    report({**result, "sync": {"status": "not_finished"}})
    with_media = settings.get("syncMedia", True)
    return {**result, "sync": sync(collection, auth, with_media=with_media)}


def import_deck(collection: Collection, deck_file: str) -> dict:
    options = collection._backend.get_import_anki_package_presets()
    log = collection.import_anki_package(
        ImportAnkiPackageRequest(package_path=deck_file, options=options)
    ).log
    return {
        "new": len(log.new),
        "updated": len(log.updated),
        "unchanged": len(log.duplicate) + len(log.first_field_match),
        "conflicting": len(log.conflicting),
    }


def sync(collection: Collection, auth: SyncAuth, *, with_media: bool) -> dict:
    """One normal sync. Never uploads or downloads the whole collection.

    Never raises: a failed sync does not undo the import.
    """
    try:
        output = collection.sync_collection(auth, with_media)
    except Exception as error:
        if isinstance(error, SyncError) and error.kind is SyncErrorKind.AUTH:
            return {"status": "signed_out"}
        return {"status": "error", "message": describe(error)}
    if output.new_endpoint:
        auth.endpoint = output.new_endpoint
    if output.required != output.NO_CHANGES:
        return {"status": "full_sync_required"}
    unsynced_notes = collection.db.scalar("select count() from notes where usn = -1")
    if unsynced_notes:
        return {"status": "notes_not_accepted", "unsynced_notes": unsynced_notes}
    if with_media:
        return wait_for_media_sync(collection)
    return {"status": "synced"}


def wait_for_media_sync(collection: Collection) -> dict:
    """The media sync runs in the background of the library."""
    deadline = time.monotonic() + MEDIA_TIMEOUT_S
    try:
        while collection.media_sync_status().active:
            if time.monotonic() > deadline:
                collection.abort_media_sync()
                return {"status": "media_not_finished"}
            time.sleep(MEDIA_POLL_INTERVAL_S)
    except Exception as error:
        return {"status": "media_not_finished", "message": describe(error)}
    return {"status": "synced"}


def describe(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


def report(result: dict) -> None:
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
