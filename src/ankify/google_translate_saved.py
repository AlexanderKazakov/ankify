"""Reads the Google Translate "Saved" snapshots written by the Ankify Chrome extension.

The extension (see `chrome-extension/` in the repository) writes one JSON file per
Chrome profile to `~/Downloads/ankify/google-translate-<install id>.json`. Each file holds the
complete saved list of one Google account. This module merges those files and keeps
track of the phrases that were already handed to the AI client.

A phrase is identified by the whole row: source language, target language, source
text and target text. The processed set is stored in `~/ankify/processed_saved_phrases.json`.
"""

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from .chrome_extension_files import EXTENSION_FILES_DIRECTORY
from .logging import get_logger

logger = get_logger(__name__)

SNAPSHOT_FILE_PATTERN = "google-translate-*.json"
PROCESSED_PHRASES_FILE = Path("~/ankify/processed_saved_phrases.json").expanduser()

SNAPSHOT_SCHEMA_VERSION = 1
PROCESSED_SCHEMA_VERSION = 1

PhraseKey = tuple[str, str, str, str]


class SnapshotError(ValueError):
    """A snapshot file is missing or cannot be read."""


@dataclass(frozen=True)
class SavedPhrase:
    source_language: str
    """Google language code, for example `en` or `zh-CN`."""
    target_language: str
    source_text: str
    target_text: str
    saved_at: str
    """ISO 8601 time when the phrase was saved. Empty when unknown."""
    account: str | None
    """Google account email, when the extension could read it."""

    @property
    def key(self) -> PhraseKey:
        return (
            self.source_language,
            self.target_language,
            self.source_text,
            self.target_text,
        )


@dataclass(frozen=True)
class NewPhrasesResult:
    new_phrases: list[SavedPhrase]
    total_saved: int
    """Number of distinct phrases across all snapshot files."""
    snapshot_files: int


def read_snapshot_file(path: Path) -> list[SavedPhrase]:
    """Reads one snapshot file. Raises SnapshotError when the file is not valid."""
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SnapshotError(f"Cannot read snapshot file {path}: {e}") from e

    if not isinstance(snapshot, dict):
        raise SnapshotError(f"Snapshot file {path} does not contain a JSON object")
    if snapshot.get("schema") != SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(
            f"Snapshot file {path} has schema {snapshot.get('schema')!r}, "
            f"expected {SNAPSHOT_SCHEMA_VERSION}. Update the Chrome extension or the server."
        )
    rows = snapshot.get("rows")
    if not isinstance(rows, list):
        raise SnapshotError(f"Snapshot file {path} has no 'rows' list")

    account = snapshot.get("account")
    if account is not None and not isinstance(account, str):
        account = None

    phrases: list[SavedPhrase] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise SnapshotError(f"Snapshot file {path}: row {index} is not an object")
        try:
            phrase = SavedPhrase(
                source_language=_required_text(row, "source_language"),
                target_language=_required_text(row, "target_language"),
                source_text=_required_text(row, "source_text"),
                target_text=_required_text(row, "target_text"),
                saved_at=str(row.get("saved_at") or ""),
                account=account,
            )
        except KeyError as e:
            raise SnapshotError(
                f"Snapshot file {path}: row {index} has no text field {e}"
            ) from e
        phrases.append(phrase)
    logger.info("Read %d saved phrases from %s", len(phrases), path)
    return phrases


def _required_text(row: dict, field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str):
        raise KeyError(field)
    return value


def read_all_snapshots(directory: Path) -> tuple[list[SavedPhrase], int]:
    """Merges every snapshot file in the directory.

    Returns the distinct phrases, oldest first, and the number of files read.
    The same phrase saved in several accounts is kept once. Without files the
    result is an empty list and zero.
    Raises SnapshotError when one of the files is not valid.
    """
    files = sorted(directory.glob(SNAPSHOT_FILE_PATTERN)) if directory.is_dir() else []

    merged: list[SavedPhrase] = []
    for path in files:
        merged.extend(read_snapshot_file(path))
    merged.sort(key=lambda phrase: phrase.saved_at)

    distinct: list[SavedPhrase] = []
    seen: set[PhraseKey] = set()
    for phrase in merged:
        if phrase.key in seen:
            continue
        seen.add(phrase.key)
        distinct.append(phrase)
    return distinct, len(files)


def load_processed_keys(path: Path) -> set[PhraseKey]:
    """Loads the set of phrases that were already returned. Missing file means empty set."""
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        phrases = data["phrases"]
        return {tuple(str(part) for part in row) for row in phrases if len(row) == 4}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SnapshotError(f"Cannot read processed phrases file {path}: {e}") from e


def save_processed_keys(path: Path, keys: set[PhraseKey]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": PROCESSED_SCHEMA_VERSION,
        "phrases": sorted(list(key) for key in keys),
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def take_new_phrases(
    snapshots_directory: Path | None = None,
    processed_file: Path | None = None,
) -> NewPhrasesResult:
    """Returns the saved phrases that were not returned before, and marks them as returned.

    Steps, in this order:
    1. Merge all snapshot files. Without files, return an empty result and leave
       the processed set untouched.
    2. Drop from the processed set every phrase that is no longer saved.
    3. Select the phrases that are not in the processed set.
    4. Add the selected phrases to the processed set and save it.
    """
    snapshots_directory = snapshots_directory or EXTENSION_FILES_DIRECTORY
    processed_file = processed_file or PROCESSED_PHRASES_FILE

    saved, file_count = read_all_snapshots(snapshots_directory)
    if file_count == 0:
        logger.info(
            "No snapshot files matching %s in %s",
            SNAPSHOT_FILE_PATTERN,
            snapshots_directory,
        )
        return NewPhrasesResult(new_phrases=[], total_saved=0, snapshot_files=0)
    saved_keys = {phrase.key for phrase in saved}

    processed = load_processed_keys(processed_file)
    pruned = processed - saved_keys
    processed &= saved_keys
    if pruned:
        logger.info(
            "Dropped %d processed phrases that are no longer saved", len(pruned)
        )

    new_phrases = [phrase for phrase in saved if phrase.key not in processed]
    processed |= {phrase.key for phrase in new_phrases}
    save_processed_keys(processed_file, processed)

    logger.info(
        "%d saved phrases in %d snapshot files, %d of them new",
        len(saved),
        file_count,
        len(new_phrases),
    )
    return NewPhrasesResult(
        new_phrases=new_phrases,
        total_saved=len(saved),
        snapshot_files=file_count,
    )


_language_names: dict[str, str] | None = None


def language_name(code: str) -> str:
    """Maps a Google language code to the language name the skill uses.

    `en` becomes `English`, `zh-CN` becomes `Chinese`. Unknown codes are returned as is.
    """
    global _language_names
    if _language_names is None:
        _language_names = _load_language_names()
    return _language_names.get(code.lower(), code)


def _load_language_names() -> dict[str, str]:
    package = resources.files("ankify.resources")
    aliases: dict[str, str] = json.loads(
        package.joinpath("language_aliases.json").read_text(encoding="utf-8")
    )
    supported = package.joinpath(
        "skills", "anki-vocabulary-builder", "references", "all-supported-languages.md"
    ).read_text(encoding="utf-8")
    # "Arabic Gulf" in the skill list is "arabic_gulf" in the alias file.
    display_names = {
        line.strip().lower().replace(" ", "_"): line.strip()
        for line in supported.splitlines()
        if line.strip()
    }
    names: dict[str, str] = {}
    for alias, canonical in aliases.items():
        display = display_names.get(canonical)
        if display is not None:
            names[alias.lower()] = display
    # Canonical names themselves are also valid input.
    for canonical, display in display_names.items():
        names.setdefault(canonical, display)
    return names


def format_markdown_table(phrases: list[SavedPhrase]) -> str:
    lines = [
        "| Source language | Target language | Source text | Target text |",
        "|---|---|---|---|",
    ]
    for phrase in phrases:
        lines.append(
            "| "
            + " | ".join(
                _markdown_cell(cell)
                for cell in (
                    language_name(phrase.source_language),
                    language_name(phrase.target_language),
                    phrase.source_text,
                    phrase.target_text,
                )
            )
            + " |"
        )
    return "\n".join(lines)


def _markdown_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")
