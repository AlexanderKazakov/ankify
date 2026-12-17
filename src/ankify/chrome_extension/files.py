"""Finds the files the Ankify Chrome extension writes.

The extension can only write below the Chrome download folder. It writes
`google-translate-<install id>.json` (see `google_translate_saved.py`) and
`text-input-<install id>.json` (see `text_input.py`) into the folder `ankify` there.
"""

from dataclasses import dataclass
from pathlib import Path

from ..logging import get_logger
from ..platforms.downloads import candidate_ankify_folders

logger = get_logger(__name__)

GOOGLE_TRANSLATE_FILE_PATTERN = "google-translate-*.json"
TEXT_INPUT_FILE_PATTERN = "text-input-*.json"


@dataclass(frozen=True)
class ExtensionFilesSearch:
    directory: Path | None
    """The first folder with files of the extension. None when there is none."""
    searched: list[Path]
    """The folders looked at, in this order."""


def find_extension_files() -> ExtensionFilesSearch:
    searched: list[Path] = []
    for folder in candidate_ankify_folders():
        searched.append(folder)
        if _has_extension_files(folder):
            logger.info("Found files of the Chrome extension in %s", folder)
            return ExtensionFilesSearch(directory=folder, searched=searched)
    return ExtensionFilesSearch(directory=None, searched=searched)


def _has_extension_files(folder: Path) -> bool:
    return folder.is_dir() and any(
        next(folder.glob(pattern), None) is not None
        for pattern in (GOOGLE_TRANSLATE_FILE_PATTERN, TEXT_INPUT_FILE_PATTERN)
    )
