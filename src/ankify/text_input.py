"""Reads the texts the app user added in the Ankify Chrome extension.

The extension (see `chrome-extension/` in the repository) writes one JSON file per
Chrome profile to `~/Downloads/ankify/text-input-<install id>.json`. Each file holds
every text the app user added in that profile and has not deleted. The texts have
no translation and no language tag. This module merges those files and keeps track
of the texts that were already handed to the AI client.

A text is identified by its content. The processed set is stored in
`~/ankify/processed_text_input.json`.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from .chrome_extension_files import EXTENSION_FILES_DIRECTORY
from .logging import get_logger

logger = get_logger(__name__)

TEXT_INPUT_FILE_PATTERN = "text-input-*.json"
PROCESSED_TEXTS_FILE = Path("~/ankify/processed_text_input.json").expanduser()

TEXT_INPUT_SCHEMA_VERSION = 1
PROCESSED_SCHEMA_VERSION = 1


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


def read_text_input_file(path: Path) -> list[InputText]:
    """Reads one text input file. Raises TextInputError when the file is not valid."""
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TextInputError(f"Cannot read text input file {path}: {e}") from e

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
    logger.info("Read %d texts from %s", len(texts), path)
    return texts


def read_all_text_input_files(directory: Path) -> tuple[list[InputText], int]:
    """Merges every text input file in the directory.

    Returns the distinct texts, oldest first, and the number of files read. The same
    text added in several Chrome profiles is kept once. Without files the result is
    an empty list and zero. Raises TextInputError when one of the files is not valid.
    """
    files = (
        sorted(directory.glob(TEXT_INPUT_FILE_PATTERN)) if directory.is_dir() else []
    )

    merged: list[InputText] = []
    for path in files:
        merged.extend(read_text_input_file(path))
    merged.sort(key=lambda item: item.added_at)

    distinct: list[InputText] = []
    seen: set[str] = set()
    for item in merged:
        if item.text in seen:
            continue
        seen.add(item.text)
        distinct.append(item)
    return distinct, len(files)


def load_processed_texts(path: Path) -> set[str]:
    """Loads the set of texts that were already returned. Missing file means empty set."""
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        texts = data["texts"]
        return {str(text) for text in texts}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise TextInputError(f"Cannot read processed texts file {path}: {e}") from e


def save_processed_texts(path: Path, texts: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": PROCESSED_SCHEMA_VERSION, "texts": sorted(texts)}
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def take_new_texts(
    directory: Path | None = None,
    processed_file: Path | None = None,
) -> NewTextsResult:
    """Returns the texts that were not returned before, and marks them as returned.

    Steps, in this order:
    1. Merge all text input files. Without files, return an empty result and leave
       the processed set untouched.
    2. Drop from the processed set every text that is no longer in the files.
    3. Select the texts that are not in the processed set.
    4. Add the selected texts to the processed set and save it.
    """
    directory = directory or EXTENSION_FILES_DIRECTORY
    processed_file = processed_file or PROCESSED_TEXTS_FILE

    texts, file_count = read_all_text_input_files(directory)
    if file_count == 0:
        logger.info(
            "No text input files matching %s in %s", TEXT_INPUT_FILE_PATTERN, directory
        )
        return NewTextsResult(new_texts=[], total_texts=0, text_input_files=0)
    current = {item.text for item in texts}

    processed = load_processed_texts(processed_file)
    pruned = processed - current
    processed &= current
    if pruned:
        logger.info(
            "Dropped %d processed texts that were deleted in the extension", len(pruned)
        )

    new_texts = [item for item in texts if item.text not in processed]
    processed |= {item.text for item in new_texts}
    save_processed_texts(processed_file, processed)

    logger.info(
        "%d texts in %d text input files, %d of them new",
        len(texts),
        file_count,
        len(new_texts),
    )
    return NewTextsResult(
        new_texts=new_texts, total_texts=len(texts), text_input_files=file_count
    )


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
