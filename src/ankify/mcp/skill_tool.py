"""The vocabulary-builder skill, offered to the AI client through an MCP tool.

The skill is a folder with a main file, SKILL.md, and reference files. The AI
client reads it through a tool and not as an MCP resource, because the model can
call a tool by itself in every MCP client. A resource reaches the model only when
the MCP client has its own tool for reading resources.
"""

from importlib import resources
from importlib.resources.abc import Traversable
from typing import Literal

import fastmcp
from fastmcp.utilities.logging import get_logger
from pydantic import Field

SKILL_NAME = "anki-vocabulary-builder"
MAIN_FILE = "SKILL.md"
REFERENCES_DIRECTORY = "references"
SKILL_TOOL_NAME = "read_vocabulary_builder_skill"

logger = get_logger(__name__)


def _skill_directory() -> Traversable:
    return resources.files("ankify.resources").joinpath("skills", SKILL_NAME)


def _file_paths_below(directory: Traversable, directory_path: str) -> list[str]:
    paths: list[str] = []
    for entry in directory.iterdir():
        # Skips files such as .DS_Store, which macOS adds to folders.
        if entry.name.startswith("."):
            continue
        entry_path = f"{directory_path}/{entry.name}"
        if entry.is_dir():
            paths.extend(_file_paths_below(entry, entry_path))
        else:
            paths.append(entry_path)
    return paths


def reference_file_paths() -> list[str]:
    """Paths of all reference files of the skill, sorted.

    A path is relative to the skill folder and uses "/", for example
    "references/note-type-basic.md". SKILL.md names its reference files in the
    same way.
    """
    references = _skill_directory().joinpath(REFERENCES_DIRECTORY)
    return sorted(_file_paths_below(references, REFERENCES_DIRECTORY))


def _file_block(path: str) -> str:
    text = _skill_directory().joinpath(*path.split("/")).read_text(encoding="utf-8")
    return f'<file path="{path}">\n{text.strip()}\n</file>'


def read_main_file() -> str:
    """SKILL.md, followed by a note on how to read the reference files."""
    return (
        f"{_file_block(MAIN_FILE)}\n\n"
        f"The reference files that {MAIN_FILE} names are not part of this answer. "
        f"To read the ones you need, call `{SKILL_TOOL_NAME}` again and pass their "
        "paths in `reference_files`. One call can return several files."
    )


def read_reference_files(paths: list[str]) -> str:
    """The requested reference files, in the requested order, each one once.

    Raises ValueError for a path that is not in reference_file_paths(). So a
    path can never lead to a file outside the references folder of the skill.
    """
    allowed = reference_file_paths()
    unknown = [path for path in paths if path not in allowed]
    if unknown:
        raise ValueError(
            f"Not a reference file of the skill: {', '.join(unknown)}. "
            f"The reference files are: {', '.join(allowed)}"
        )
    # dict.fromkeys removes repeated paths and keeps the order.
    return "\n\n".join(_file_block(path) for path in dict.fromkeys(paths))


def register_skill_tool(server: fastmcp.FastMCP) -> None:
    """Registers the tool that returns the vocabulary-builder skill."""
    # The list of allowed values goes into the tool definition, so the model sees
    # which reference files exist before it calls the tool.
    reference_file = Literal[tuple(reference_file_paths())]

    # output_schema=None: with an output schema FastMCP sends the returned text a
    # second time as structured content, and ChatGPT gives both copies to the model.
    @server.tool(
        name=SKILL_TOOL_NAME,
        annotations={"readOnlyHint": True},
        output_schema=None,
    )
    def read_vocabulary_builder_skill(
        reference_files: list[reference_file] = Field(
            default_factory=list,
            description=(
                "Paths of the reference files to return. Leave it out to get "
                f"{MAIN_FILE}."
            ),
        ),
    ) -> str:
        """
        Returns the instructions of this server for building a high-quality Anki
        vocabulary deck. They are called the anki-vocabulary-builder skill.

        IMPORTANT: Call this tool before any other work with vocabulary or Anki
        and before any other tool of this server. Follow the returned instructions
        precisely. They are NOT files on disk and NOT a local or built-in skill -
        this tool is the only way to read them.

        The skill has a main file, SKILL.md, and reference files:

        - Call without arguments: returns SKILL.md only. Do this first. Do not
          repeat it while the text of SKILL.md is still in the conversation.
        - Call with `reference_files`: returns only the listed reference files.
          SKILL.md names them by path, for example `references/note-type-basic.md`.
          As soon as the note type and the two languages are known, request the
          file of that note type and the files of both languages in one call. A
          language without a file in `references/language-specific-instructions`
          has no specific instructions.

        Returns:
            The text of each file inside <file path="..."> tags.
        """
        logger.info(
            "Received TOOL request: %s: reference_files %s",
            SKILL_TOOL_NAME,
            reference_files,
        )
        if not reference_files:
            return read_main_file()
        return read_reference_files(reference_files)
