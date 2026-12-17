"""The tool get_new_input_from_Chrome_extension, for both servers."""

import inspect
from collections.abc import Awaitable, Callable

import fastmcp
from fastmcp.utilities.logging import get_logger

from ..chrome_extension.google_translate_saved import (
    NewPhrasesResult,
    format_markdown_table,
)
from ..chrome_extension.text_input import NewTextsResult, format_markdown_list

logger = get_logger(__name__)


def register_extension_input_tool(
    server: fastmcp.FastMCP,
    take_new_input: Callable[[], Awaitable[str]],
    description_of_empty_result: str,
) -> None:
    """Registers the tool. `take_new_input` returns the text of the answer."""

    async def get_new_input_from_Chrome_extension() -> str:
        """
        Returns the input the user collected in the Ankify Chrome extension since
        the last call: the phrases the user saved in Google Translate, and the texts
        the user added in the extension.

        The Google Translate phrases come as a Markdown table with the columns:
        Source language, Target language, Source text, Target text. Rows may go in
        both directions (for example English to Russian and Russian to English). The
        Google translation in each row is a hint, not the final card text. The added
        texts come as a free-form text, with or without translation.

        IMPORTANT: Before using the result, call the tool
        read_vocabulary_builder_skill of this same server (ankify) and follow the
        instructions it returns.

        Every returned item is marked as returned in the same call. Calling the
        tool again in the same conversation returns nothing new. Keep the returned
        result in the conversation instead of calling the tool again.

        Items the user removed from the Google Translate "Saved" list or deleted in
        the extension are forgotten, so adding them again later makes them new again.

        Returns:
            One status line per source, followed by its new items when there are any.
        """
        logger.info("Received TOOL request: get_new_input_from_Chrome_extension")
        return await take_new_input()

    description = inspect.getdoc(get_new_input_from_Chrome_extension)
    server.tool(
        get_new_input_from_Chrome_extension,
        description=f"{description}\n    {description_of_empty_result}",
    )


def format_new_input(
    phrases: NewPhrasesResult,
    texts: NewTextsResult,
    *,
    phrases_place: str,
    texts_place: str,
) -> str:
    """The answer of the tool. A place is what one upload or file is called."""
    return "\n\n".join(
        [
            _source_status(
                "Google Translate saved phrases",
                total=phrases.total_saved,
                places=phrases.snapshot_files,
                place=phrases_place,
                returned=len(phrases.new_phrases),
                left=phrases.new_phrases_left,
                listing=format_markdown_table(phrases.new_phrases),
            ),
            _source_status(
                "Texts added in the Chrome extension",
                total=texts.total_texts,
                places=texts.text_input_files,
                place=texts_place,
                returned=len(texts.new_texts),
                left=texts.new_texts_left,
                listing=format_markdown_list(texts.new_texts),
            ),
        ]
    )


def _source_status(
    label: str,
    *,
    total: int,
    places: int,
    place: str,
    returned: int,
    left: int,
    listing: str,
) -> str:
    """One section of the answer."""
    if total == 0:
        return f"{label}: none."
    places_text = f"{places} {place}" if places == 1 else f"{places} {place}s"
    if returned == 0:
        return f"{label}: {total} in {places_text}, none of them new."
    if left:
        return (
            f"{label}: {total} in {places_text}, {returned + left} of them new. They "
            f"do not fit into one answer. The {returned} oldest ones are listed below. "
            f"The other {left} stay new. Call this tool again when the user wants "
            f"them.\n\n{listing}"
        )
    return (
        f"{label}: {total} in {places_text}, {returned} of them new, "
        f"listed below oldest first.\n\n{listing}"
    )
