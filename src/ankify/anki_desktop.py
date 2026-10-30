"""Imports a finished deck into the Anki desktop app and syncs it to AnkiWeb.

Nothing here needs the app user to click anything. It works on macOS with Anki
installed through the Anki launcher (Anki 25.06 or later), which keeps Anki's own
Python environment under `~/Library/Application Support/AnkiProgramFiles`.

The steps for one deck:

1. Import. A short script runs with Anki's own Python interpreter, so the library
   version always matches the installed Anki. It opens the collection, writes a
   backup into Anki's backups folder, imports the `.apkg` with the same call the
   Import dialog uses, and closes the collection. This needs Anki to be closed:
   while Anki is open it holds an exclusive lock on the collection.
2. Sync. Anki is started as a background-only process: no window, no Dock icon.
   Anki syncs on profile open. As soon as it holds the collection, it receives the
   normal quit request, syncs once more on close, writes its backup and exits.
   Then the collection is checked for notes that AnkiWeb has not received.
3. Fallback. If Anki is open, the deck file is handed to it, which shows the Import
   dialog, and the app user clicks Import.

All paths are hardcoded on purpose. See README.md, section
"Automatic import into Anki".
"""

import io
import json
import pickle
import sqlite3
import subprocess
import sys
import time
import os
from dataclasses import dataclass
from pathlib import Path

from .logging import get_logger

logger = get_logger(__name__)

ANKI_PROGRAM_FILES = Path("~/Library/Application Support/AnkiProgramFiles").expanduser()
ANKI_PYTHON = ANKI_PROGRAM_FILES / ".venv" / "bin" / "python"
ANKI_PROFILES_DIRECTORY = Path("~/Library/Application Support/Anki2").expanduser()
ANKI_APP_EXECUTABLES = Path("/Applications/Anki.app/Contents/MacOS")
BACKGROUND_ANKI_LOG = Path("~/ankify/anki-background.log").expanduser()

PROFILE_LOAD_TIMEOUT_S = 30.0
QUIT_TIMEOUT_S = 90.0
KILL_TIMEOUT_S = 10.0
IMPORT_TIMEOUT_S = 300.0
LOCK_POLL_INTERVAL_S = 0.25

# Every Anki started by the launcher, and the one started here, runs `aqt.run()`.
ANKI_PROCESS_PATTERN = r"aqt\.run\(\)"

# Runs with Anki's own interpreter. Arguments: collection path, deck path, backup folder.
# Prints one JSON line.
IMPORT_SCRIPT = r"""
import json
import sys

from anki.collection import Collection, ImportAnkiPackageOptions, ImportAnkiPackageRequest

collection_path, deck_path, backup_folder = sys.argv[1:4]
try:
    col = Collection(collection_path)
except Exception as error:
    status = "collection_in_use" if "already open" in str(error) else "error"
    print(json.dumps({"status": status, "message": str(error)}))
    sys.exit(0)
try:
    backup_written = col.create_backup(
        backup_folder=backup_folder, force=True, wait_for_completion=True
    )
    try:
        # The options the app user last chose in the Import dialog.
        options = col._backend.get_import_anki_package_presets()
    except AttributeError:
        options = ImportAnkiPackageOptions()
    log = col.import_anki_package(
        ImportAnkiPackageRequest(package_path=deck_path, options=options)
    ).log
    result = {
        "status": "ok",
        "backup_written": backup_written,
        "new": len(log.new),
        "updated": len(log.updated),
        "duplicate": len(log.duplicate),
        "first_field_match": len(log.first_field_match),
        "conflicting": len(log.conflicting),
        "found_notes": log.found_notes,
    }
except Exception as error:
    result = {"status": "error", "message": f"{type(error).__name__}: {error}"}
finally:
    col.close()
print(json.dumps(result))
"""

# The same command the Anki launcher runs, plus a watchdog: when the process that
# started Anki (this server) is gone, Anki exits at once. Otherwise a hidden Anki
# would stay alive and swallow the app user's next normal Anki start. The parent
# pid is passed as an argument, because the child may start after the parent died.
BACKGROUND_ANKI_COMMAND = """
import os
import sys
import threading
import time

parent_pid = int(sys.argv[1])
del sys.argv[1:]


def _parent_is_alive():
    try:
        os.kill(parent_pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stop_with_parent():
    while True:
        time.sleep(2)
        if not _parent_is_alive():
            os._exit(1)


threading.Thread(target=_stop_with_parent, daemon=True).start()
import aqt

sys.argv[0] = "Anki"
aqt.run()
"""


class AnkiDesktopError(RuntimeError):
    """The Anki desktop installation cannot be used."""


@dataclass(frozen=True)
class ImportOutcome:
    status: str
    """`ok`, `collection_in_use` or `error`."""
    message: str = ""
    new_notes: int = 0
    updated_notes: int = 0
    unchanged_notes: int = 0
    """Notes already present with the same content."""
    conflicting_notes: int = 0
    """Notes already present with another note type. Anki skips them."""
    backup_written: bool = False


@dataclass(frozen=True)
class SyncOutcome:
    synced: bool
    message: str
    unsynced_notes: int | None = None


@dataclass(frozen=True)
class DeliveryResult:
    imported: bool
    synced: bool
    message: str
    """Text for the AI client. It says what happened and what the app user must do."""


def is_available() -> bool:
    """True when Anki is installed through the launcher and has a profile."""
    return (
        sys.platform == "darwin"
        and ANKI_PYTHON.exists()
        and any(ANKI_PROFILES_DIRECTORY.glob("*/collection.anki2"))
    )


def deliver_deck(deck_file: Path) -> DeliveryResult:
    """Imports the deck into Anki and syncs it. Never raises, the result says what happened."""
    try:
        collection = find_collection()
        outcome = import_deck(deck_file, collection)
    except Exception as error:
        logger.error("Automatic import into Anki failed: %s", error)
        return DeliveryResult(
            imported=False,
            synced=False,
            message=(
                f"Automatic import into Anki failed: {error}. "
                "Open the deck file to import it by hand."
            ),
        )

    if outcome.status == "collection_in_use":
        logger.info("Anki is open. Handing the deck file to it.")
        open_in_anki(deck_file)
        return DeliveryResult(
            imported=False,
            synced=False,
            message=(
                "Anki is open, so the deck was handed to it. Click Import in the Anki "
                "window to finish. Anki syncs when you close it."
            ),
        )
    if outcome.status != "ok":
        logger.error("Automatic import into Anki failed: %s", outcome.message)
        return DeliveryResult(
            imported=False,
            synced=False,
            message=(
                f"Automatic import into Anki failed: {outcome.message}. "
                "Open the deck file to import it by hand."
            ),
        )

    summary = import_summary(outcome)
    logger.info("%s", summary)
    try:
        sync = sync_with_anki(collection)
    except Exception as error:
        logger.error("Background sync failed: %s", error)
        sync = SyncOutcome(synced=False, message=f"Background sync failed: {error}.")
    if sync.synced:
        return DeliveryResult(
            imported=True, synced=True, message=f"{summary} {sync.message}"
        )
    logger.warning("%s", sync.message)
    return DeliveryResult(
        imported=True,
        synced=False,
        message=(
            f"{summary} Sync to AnkiWeb not confirmed: {sync.message} The cards are "
            "in your Anki collection and sync the next time you open Anki."
        ),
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


# Anki installation
##########################################################################


def find_collection(profiles_directory: Path = ANKI_PROFILES_DIRECTORY) -> Path:
    """Returns the collection file of the Anki profile to use.

    With one profile it is that one. With several profiles it is the profile Anki
    loaded last, read from Anki's preferences file.
    """
    collections = sorted(profiles_directory.glob("*/collection.anki2"))
    if not collections:
        raise AnkiDesktopError(
            f"No Anki profile with a collection found in {profiles_directory}"
        )
    if len(collections) == 1:
        return collections[0]
    last_profile = last_loaded_profile_name(profiles_directory / "prefs21.db")
    for collection in collections:
        if collection.parent.name == last_profile:
            return collection
    names = ", ".join(collection.parent.name for collection in collections)
    raise AnkiDesktopError(
        f"Several Anki profiles found ({names}) and the last used one is unknown"
    )


class _AnyClass:
    """Stands in for every class while reading Anki's preferences pickle."""

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __setstate__(self, state) -> None:
        pass


class _ClassFreeUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str):
        return _AnyClass


def last_loaded_profile_name(preferences_file: Path) -> str | None:
    """Reads the name of the profile Anki loaded last. None when it cannot be read."""
    try:
        connection = sqlite3.connect(f"file:{preferences_file}?mode=ro", uri=True)
        try:
            row = connection.execute(
                "select data from profiles where name = '_global'"
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        global_settings = _ClassFreeUnpickler(io.BytesIO(row[0])).load()
        name = global_settings.get("last_loaded_profile_name")
        return name if isinstance(name, str) else None
    except Exception as error:
        logger.warning("Cannot read the last loaded Anki profile: %s", error)
        return None


def anki_environment(*, background: bool) -> dict[str, str]:
    """Environment for Anki's interpreter. It does not inherit this server's Python settings."""
    environment = {
        key: os.environ[key]
        for key in (
            "HOME",
            "USER",
            "LOGNAME",
            "PATH",
            "LANG",
            "LC_ALL",
            "LC_CTYPE",
            "TMPDIR",
        )
        if key in os.environ
    }
    environment.update(
        {
            "ANKI_LAUNCHER": str(ANKI_APP_EXECUTABLES / "launcher"),
            "ANKI_LAUNCHER_UV": str(ANKI_APP_EXECUTABLES / "uv"),
            "UV_PROJECT": str(ANKI_PROGRAM_FILES),
        }
    )
    if background:
        # Keeps the process a background process: no window, no Dock icon, never active.
        environment["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] = "1"
    return environment


def anki_is_running() -> bool:
    completed = subprocess.run(
        ["pgrep", "-f", ANKI_PROCESS_PATTERN], capture_output=True, text=True
    )
    return completed.returncode == 0


# Import
##########################################################################


def import_deck(deck_file: Path, collection: Path) -> ImportOutcome:
    """Imports the deck with Anki's own interpreter. Needs Anki to be closed."""
    backup_folder = collection.parent / "backups"
    backup_folder.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            str(ANKI_PYTHON),
            "-c",
            IMPORT_SCRIPT,
            str(collection),
            str(deck_file.resolve()),
            str(backup_folder),
        ],
        env=anki_environment(background=False),
        capture_output=True,
        text=True,
        timeout=IMPORT_TIMEOUT_S,
    )
    return parse_import_output(completed.stdout, completed.stderr, completed.returncode)


def parse_import_output(stdout: str, stderr: str, return_code: int) -> ImportOutcome:
    lines = [line for line in stdout.splitlines() if line.strip()]
    try:
        data = json.loads(lines[-1])
        status = data["status"]
    except (IndexError, ValueError, KeyError, TypeError):
        details = stderr.strip().splitlines()[-1] if stderr.strip() else "no output"
        return ImportOutcome(
            status="error",
            message=f"Import script failed (exit code {return_code}): {details}",
        )
    if status != "ok":
        return ImportOutcome(status=status, message=str(data.get("message", "")))
    return ImportOutcome(
        status="ok",
        new_notes=int(data.get("new", 0)),
        updated_notes=int(data.get("updated", 0)),
        unchanged_notes=int(data.get("duplicate", 0))
        + int(data.get("first_field_match", 0)),
        conflicting_notes=int(data.get("conflicting", 0)),
        backup_written=bool(data.get("backup_written", False)),
    )


def open_in_anki(deck_file: Path) -> None:
    """Hands the deck file to the running Anki, which shows its Import dialog."""
    subprocess.run(["open", str(deck_file.resolve())], check=False)


# Sync
##########################################################################


def sync_with_anki(collection: Path) -> SyncOutcome:
    """Starts Anki in the background, lets it sync on open and close, and checks the result."""
    if anki_is_running():
        return SyncOutcome(
            synced=False,
            message="Anki is already running, so no background sync was started.",
        )
    process = start_background_anki()
    try:
        if not wait_until_collection_locked(
            collection, process, PROFILE_LOAD_TIMEOUT_S
        ):
            return SyncOutcome(
                synced=False,
                message=(
                    f"Anki did not open the collection within "
                    f"{PROFILE_LOAD_TIMEOUT_S:.0f} seconds. See {BACKGROUND_ANKI_LOG}."
                ),
            )
        exited = quit_anki(process, QUIT_TIMEOUT_S)
    finally:
        stop_process(process)
    if not exited:
        return SyncOutcome(
            synced=False,
            message=(
                f"Anki did not finish within {QUIT_TIMEOUT_S:.0f} seconds after the quit "
                "request and was stopped. It probably waits for an answer in a sync dialog."
            ),
        )
    unsynced = count_unsynced_notes(collection)
    if unsynced == 0:
        return SyncOutcome(synced=True, message="Synced to AnkiWeb.", unsynced_notes=0)
    return SyncOutcome(
        synced=False,
        message=f"{unsynced} notes were not accepted by AnkiWeb. Open Anki once to see the reason.",
        unsynced_notes=unsynced,
    )


def start_background_anki() -> subprocess.Popen:
    BACKGROUND_ANKI_LOG.parent.mkdir(parents=True, exist_ok=True)
    with BACKGROUND_ANKI_LOG.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            [str(ANKI_PYTHON), "-c", BACKGROUND_ANKI_COMMAND, str(os.getpid())],
            env=anki_environment(background=True),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )
    logger.info("Started Anki in the background, pid %s", process.pid)
    return process


def wait_until_collection_locked(
    collection: Path, process: subprocess.Popen, timeout_s: float
) -> bool:
    """True once Anki holds the collection, which means the profile is loaded."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if process.poll() is not None:
            logger.error(
                "Background Anki exited early with code %s", process.returncode
            )
            return False
        if collection_is_locked(collection):
            return True
        time.sleep(LOCK_POLL_INTERVAL_S)
    return False


def collection_is_locked(collection: Path) -> bool:
    """True while another process holds the collection. Anki takes an exclusive lock."""
    try:
        connection = sqlite3.connect(
            f"file:{collection}?mode=ro", uri=True, timeout=0.2
        )
        try:
            connection.execute("select 1 from col").fetchone()
        finally:
            connection.close()
    except sqlite3.OperationalError as error:
        if "locked" in str(error):
            return True
        raise
    return False


def quit_anki(process: subprocess.Popen, timeout_s: float) -> bool:
    """Sends the normal quit request, as Cmd+Q does. True when Anki exited in time."""
    script = (
        'ObjC.import("AppKit"); '
        "var app = $.NSRunningApplication.runningApplicationWithProcessIdentifier"
        f"({process.pid}); "
        "app.isNil() ? false : app.terminate"
    )
    subprocess.run(["osascript", "-l", "JavaScript", "-e", script], capture_output=True)
    try:
        process.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False
    logger.info("Background Anki exited with code %s", process.returncode)
    return True


def stop_process(process: subprocess.Popen) -> None:
    """Makes sure the background Anki is gone. A killed Anki is as safe as a crashed one."""
    if process.poll() is not None:
        return
    logger.warning("Stopping background Anki, pid %s", process.pid)
    process.terminate()
    try:
        process.wait(timeout=KILL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=KILL_TIMEOUT_S)


def count_unsynced_notes(collection: Path) -> int:
    connection = sqlite3.connect(f"file:{collection}?mode=ro", uri=True, timeout=5)
    try:
        return connection.execute(
            "select count(*) from notes where usn = -1"
        ).fetchone()[0]
    finally:
        connection.close()
