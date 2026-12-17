"""Reads the texts the app user added in the Ankify Chrome extension.

The extension (see `chrome-extension/` in the repository) writes one JSON file per
Chrome profile, `text-input-<install id>.json` in the Downloads folder. Each file holds
every text the app user added in that profile and has not deleted. The texts have
no translation and no language tag. This module merges those files and keeps track
of the texts that were already handed to the AI client.

A text is identified by its content. The texts already returned are stored in
`~/ankify/processed_text_input.json`, grouped by the text input file they were read
from. A text is forgotten when every text input file that listed it is present and
no longer lists it. A missing text input file forgets nothing.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from ..logging import get_logger
from .answer_length import count_fitting
from .files import TEXT_INPUT_FILE_PATTERN

logger = get_logger(__name__)

PROCESSED_TEXTS_FILE = Path("~/ankify/processed_text_input.json").expanduser()

TEXT_INPUT_SCHEMA_VERSION = 1
PROCESSED_SCHEMA_VERSION = 1

ProcessedTexts = dict[str, set[str]]
"""The texts already returned, grouped by text input file name."""


class TextInputError(ValueError):
    """A text input file cannot be read."""


@dataclass(frozen=True)
class InputText:
    text: str
    """The text as the app user typed it, without white space at the ends."""
    added_at: str
    """ISO 8601 time when the text was added. Empty when unknown."""
    edited_at: str | None
    """ISO 8601 time of the last edit, or None when the text was never edited."""


@dataclass(frozen=True)
class NewTextsResult:
    new_texts: list[InputText]
    total_texts: int
    """Number of distinct texts across all text input files."""
    text_input_files: int
    new_texts_left: int = 0
    """Number of new texts that did not fit into this result. They stay new."""


def read_text_input_file(path: Path) -> list[InputText]:
    """Reads one text input file. Raises TextInputError when the file is not valid."""
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TextInputError(f"Cannot read text input file {path}: {e}") from e
    texts = parse_text_input(content, path)
    logger.info("Read %d texts from %s", len(texts), path)
    return texts


def parse_text_input(content: object, path: Path | str) -> list[InputText]:
    """Reads the decoded JSON of a text input file. `path` is named in the errors."""
    if not isinstance(content, dict):
        raise TextInputError(f"Text input file {path} does not contain a JSON object")
    if content.get("schema") != TEXT_INPUT_SCHEMA_VERSION:
        raise TextInputError(
            f"Text input file {path} has schema {content.get('schema')!r}, "
            f"expected {TEXT_INPUT_SCHEMA_VERSION}. Update the Chrome extension or the server."
        )
    rows = content.get("texts")
    if not isinstance(rows, list):
        raise TextInputError(f"Text input file {path} has no 'texts' list")

    texts: list[InputText] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            raise TextInputError(
                f"Text input file {path}: entry {index} has no 'text' string"
            )
        text = row["text"].strip()
        if not text:
            continue
        edited_at = row.get("edited_at")
        texts.append(
            InputText(
                text=text,
                added_at=str(row.get("added_at") or ""),
                edited_at=edited_at if isinstance(edited_at, str) else None,
            )
        )
    return texts


def read_all_text_input_files(directory: Path) -> dict[str, list[InputText]]:
    """Reads every text input file in the directory.

    Returns the texts of each file by file name, in file name order. Without files
    the result is empty. Raises TextInputError when one of the files is not valid.
    """
    files = (
        sorted(directory.glob(TEXT_INPUT_FILE_PATTERN)) if directory.is_dir() else []
    )
    return {path.name: read_text_input_file(path) for path in files}


def merge_text_input_files(files: dict[str, list[InputText]]) -> list[InputText]:
    """Returns the distinct texts of all text input files, oldest first.

    The same text added in several Chrome profiles is kept once.
    """
    merged = [item for items in files.values() for item in items]
    merged.sort(key=lambda item: item.added_at)

    distinct: list[InputText] = []
    seen: set[str] = set()
    for item in merged:
        if item.text in seen:
            continue
        seen.add(item.text)
        distinct.append(item)
    return distinct


def load_processed_texts(path: Path) -> ProcessedTexts:
    """Loads the texts that were already returned, by text input file name.

    A missing file means nothing was returned yet. Groups without texts are left out.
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
            str(file_name): {str(text) for text in texts}
            for file_name, texts in data["files"].items()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise TextInputError(f"Cannot read processed texts file {path}: {e}") from e
    return {file_name: texts for file_name, texts in groups.items() if texts}


def save_processed_texts(path: Path, processed: ProcessedTexts) -> None:
    """Writes the processed texts. Groups without texts are left out."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": PROCESSED_SCHEMA_VERSION,
        "files": {
            file_name: sorted(texts)
            for file_name, texts in sorted(processed.items())
            if texts
        },
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def select_new_texts(
    files: dict[str, list[InputText]],
    processed: ProcessedTexts,
    max_characters: int | None = None,
) -> tuple[NewTextsResult, ProcessedTexts]:
    """Returns the texts that are in no group of `processed`, and the new groups.

    The new group of every file holds the texts that the file holds now. This marks the
    returned texts and forgets the texts the app user deleted in that profile. Groups
    without a file stay as they are.

    With `max_characters` only the oldest new texts that fit are returned. The other
    ones are not marked.
    """
    texts = merge_text_input_files(files)
    processed_before: set[str] = set().union(*processed.values())
    new_texts = [item for item in texts if item.text not in processed_before]
    fitting = count_fitting(
        [_length_in_list(item) for item in new_texts], max_characters
    )
    left = {item.text for item in new_texts[fitting:]}

    processed_after = dict(processed)
    for file_name, items in files.items():
        current = {item.text for item in items}
        dropped = processed.get(file_name, set()) - current
        if dropped:
            logger.info(
                "Dropped %d processed texts that are no longer in %s",
                len(dropped),
                file_name,
            )
        processed_after[file_name] = current - left

    logger.info(
        "%d texts in %d text input files, %d of them new",
        len(texts),
        len(files),
        len(new_texts),
    )
    result = NewTextsResult(
        new_texts=new_texts[:fitting],
        total_texts=len(texts),
        text_input_files=len(files),
        new_texts_left=len(left),
    )
    return result, processed_after


def take_new_texts(
    directory: Path,
    processed_file: Path | None = None,
) -> NewTextsResult:
    """Returns the texts that were not returned before, and marks them as returned.

    Without text input files the result is empty, and the processed texts stay as they
    are.
    """
    processed_file = processed_file or PROCESSED_TEXTS_FILE

    files = read_all_text_input_files(directory)
    if not files:
        logger.info(
            "No text input files matching %s in %s", TEXT_INPUT_FILE_PATTERN, directory
        )
        return NewTextsResult(new_texts=[], total_texts=0, text_input_files=0)

    result, processed = select_new_texts(files, load_processed_texts(processed_file))
    save_processed_texts(processed_file, processed)
    return result


def _length_in_list(item: InputText) -> int:
    """At most this many characters does the text take in format_markdown_list."""
    # The number or the indentation, and the line break, for numbers below 100,000.
    return len(item.text) + 8 * max(len(item.text.splitlines()), 1)


def format_markdown_list(texts: list[InputText]) -> str:
    """A numbered list. Line breaks inside a text are kept as indented lines."""
    lines: list[str] = []
    for number, item in enumerate(texts, start=1):
        prefix = f"{number}. "
        text_lines = item.text.splitlines() or [""]
        lines.append(prefix + text_lines[0])
        indent = " " * len(prefix)
        lines.extend(indent + line for line in text_lines[1:])
    return "\n".join(lines)
