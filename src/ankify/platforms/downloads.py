"""Finds the `ankify` folder in Downloads.

The server writes the finished decks there, and the Chrome extension writes its
files there. Everything in the folder can be deleted at any time.
"""

import json
from collections.abc import Iterator
from pathlib import Path

from ..logging import get_logger
from . import current_platform

logger = get_logger(__name__)

FOLDER_NAME = "ankify"


def ankify_folder() -> Path:
    """Where the server writes the finished decks. The folder may not exist yet."""
    return next(candidate_ankify_folders())


def candidate_ankify_folders() -> Iterator[Path]:
    """All places where the folder may be, the most likely one first, without repeats.

    1. In the Downloads folder the system reports.
    2. In `~/Downloads`.
    3. In the download folder set in Chrome, when the app user changed it there.
    """
    seen: set[Path] = set()
    for downloads_folder in _downloads_folders():
        folder = downloads_folder / FOLDER_NAME
        if folder not in seen:
            seen.add(folder)
            yield folder


def _downloads_folders() -> Iterator[Path]:
    platform = current_platform()
    reported = platform.downloads_folder()
    if reported is not None:
        yield reported
    yield Path.home() / "Downloads"
    for chrome_data_folder in platform.chrome_data_folders():
        yield from _folders_set_in_chrome(chrome_data_folder)


def _folders_set_in_chrome(chrome_data_folder: Path) -> Iterator[Path]:
    """The download folders from the settings of all Chrome profiles."""
    for preferences_file in sorted(chrome_data_folder.glob("*/Preferences")):
        try:
            preferences = json.loads(preferences_file.read_text(encoding="utf-8"))
            folder = preferences["download"]["default_directory"]
        except (KeyError, TypeError):
            # The app user did not change the folder in this profile.
            continue
        except (OSError, ValueError) as error:
            logger.info("Cannot read %s: %s", preferences_file, error)
            continue
        if isinstance(folder, str) and Path(folder).is_absolute():
            yield Path(folder)
