"""Reads the Google Translate "Saved" snapshots written by the Ankify Chrome extension.

The extension (see `chrome-extension/` in the repository) writes one JSON file per
Chrome profile, `google-translate-<install id>.json` in the Downloads folder. Each
file holds the complete saved list of one Google account. This module merges those
files and keeps track of the phrases that were already handed to the AI client.

A phrase is identified by the whole row: source language, target language, source
text and target text. The phrases already returned are stored in
`~/ankify/processed_saved_phrases.json`, grouped by the snapshot file they were read
from. A phrase is forgotten when every snapshot file that listed it is present and
no longer lists it. A missing snapshot file forgets nothing.
"""

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from ..logging import get_logger
from .answer_length import count_fitting
from .files import GOOGLE_TRANSLATE_FILE_PATTERN

logger = get_logger(__name__)

PROCESSED_PHRASES_FILE = Path("~/ankify/processed_saved_phrases.json").expanduser()

SNAPSHOT_SCHEMA_VERSION = 1
PROCESSED_SCHEMA_VERSION = 1

PhraseKey = tuple[str, str, str, str]
ProcessedKeys = dict[str, set[PhraseKey]]
"""The phrases already returned, grouped by snapshot file name."""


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
    new_phrases_left: int = 0
    """Number of new phrases that did not fit into this result. They stay new."""


def read_snapshot_file(path: Path) -> list[SavedPhrase]:
    """Reads one snapshot file. Raises SnapshotError when the file is not valid."""
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SnapshotError(f"Cannot read snapshot file {path}: {e}") from e
    phrases = parse_snapshot(snapshot, path)
    logger.info("Read %d saved phrases from %s", len(phrases), path)
    return phrases


def parse_snapshot(snapshot: object, path: Path | str) -> list[SavedPhrase]:
    """Reads the decoded JSON of a snapshot file. `path` is named in the errors."""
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
    return phrases


def _required_text(row: dict, field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str):
        raise KeyError(field)
    return value


def read_all_snapshots(directory: Path) -> dict[str, list[SavedPhrase]]:
    """Reads every snapshot file in the directory.

    Returns the phrases of each file by file name, in file name order. Without
    files the result is empty.
    Raises SnapshotError when one of the files is not valid.
    """
    files = (
        sorted(directory.glob(GOOGLE_TRANSLATE_FILE_PATTERN))
        if directory.is_dir()
        else []
    )
    return {path.name: read_snapshot_file(path) for path in files}


def merge_snapshots(snapshots: dict[str, list[SavedPhrase]]) -> list[SavedPhrase]:
    """Returns the distinct phrases of all snapshot files, oldest first.

    The same phrase saved in several accounts is kept once.
    """
    merged = [phrase for phrases in snapshots.values() for phrase in phrases]
    merged.sort(key=lambda phrase: phrase.saved_at)

    distinct: list[SavedPhrase] = []
    seen: set[PhraseKey] = set()
    for phrase in merged:
        if phrase.key in seen:
            continue
        seen.add(phrase.key)
        distinct.append(phrase)
    return distinct


def load_processed_keys(path: Path) -> ProcessedKeys:
    """Loads the phrases that were already returned, by snapshot file name.

    A missing file means nothing was returned yet. Groups without phrases are left out.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["schema"] != PROCESSED_SCHEMA_VERSION:
            raise ValueError(
                f"schema {data['schema']!r} is not {PROCESSED_SCHEMA_VERSION}"
            )
        groups = {
            str(file_name): {
                tuple(str(part) for part in row) for row in rows if len(row) == 4
            }
            for file_name, rows in data["files"].items()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SnapshotError(f"Cannot read processed phrases file {path}: {e}") from e
    return {file_name: keys for file_name, keys in groups.items() if keys}


def save_processed_keys(path: Path, processed: ProcessedKeys) -> None:
    """Writes the processed phrases. Groups without phrases are left out."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": PROCESSED_SCHEMA_VERSION,
        "files": {
            file_name: sorted(list(key) for key in keys)
            for file_name, keys in sorted(processed.items())
            if keys
        },
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def select_new_phrases(
    snapshots: dict[str, list[SavedPhrase]],
    processed: ProcessedKeys,
    max_characters: int | None = None,
) -> tuple[NewPhrasesResult, ProcessedKeys]:
    """Returns the phrases that are in no group of `processed`, and the new groups.

    The new group of every snapshot holds the phrases that the snapshot holds now. This
    marks the returned phrases and forgets the phrases the app user removed from that
    account. Groups without a snapshot stay as they are.

    With `max_characters` only the oldest new phrases that fit are returned. The other
    ones are not marked.
    """
    saved = merge_snapshots(snapshots)
    processed_before: set[PhraseKey] = set().union(*processed.values())
    new_phrases = [phrase for phrase in saved if phrase.key not in processed_before]
    fitting = count_fitting(
        [len(_markdown_row(phrase)) + 1 for phrase in new_phrases],
        max_characters,
    )
    left = {phrase.key for phrase in new_phrases[fitting:]}

    processed_after = dict(processed)
    for file_name, phrases in snapshots.items():
        keys = {phrase.key for phrase in phrases}
        dropped = processed.get(file_name, set()) - keys
        if dropped:
            logger.info(
                "Dropped %d processed phrases that are no longer in %s",
                len(dropped),
                file_name,
            )
        processed_after[file_name] = keys - left

    logger.info(
        "%d saved phrases in %d snapshot files, %d of them new",
        len(saved),
        len(snapshots),
        len(new_phrases),
    )
    result = NewPhrasesResult(
        new_phrases=new_phrases[:fitting],
        total_saved=len(saved),
        snapshot_files=len(snapshots),
        new_phrases_left=len(left),
    )
    return result, processed_after


def take_new_phrases(
    snapshots_directory: Path,
    processed_file: Path | None = None,
) -> NewPhrasesResult:
    """Returns the saved phrases that were not returned before, and marks them as returned.

    Without snapshot files the result is empty, and the processed phrases stay as they
    are.
    """
    processed_file = processed_file or PROCESSED_PHRASES_FILE

    snapshots = read_all_snapshots(snapshots_directory)
    if not snapshots:
        logger.info(
            "No snapshot files matching %s in %s",
            GOOGLE_TRANSLATE_FILE_PATTERN,
            snapshots_directory,
        )
        return NewPhrasesResult(new_phrases=[], total_saved=0, snapshot_files=0)

    result, processed = select_new_phrases(
        snapshots, load_processed_keys(processed_file)
    )
    save_processed_keys(processed_file, processed)
    return result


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
    lines.extend(_markdown_row(phrase) for phrase in phrases)
    return "\n".join(lines)


def _markdown_row(phrase: SavedPhrase) -> str:
    cells = (
        language_name(phrase.source_language),
        language_name(phrase.target_language),
        phrase.source_text,
        phrase.target_text,
    )
    return "| " + " | ".join(_markdown_cell(cell) for cell in cells) + " |"


def _markdown_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")
