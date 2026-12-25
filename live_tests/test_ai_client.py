"""A real AI model as the AI client: Claude Code talks with the app user and calls the
tools of the public server.

The other live tests call the tools themselves. These journeys show what only a model
can show: whether the tool descriptions, the instructions of the server and the skill
lead it to the right steps. They check the tool calls and the deck, and not the words
of the model, because the words are different in every run. Run them with

    uv run pytest live_tests --ai-client
"""

import json
import re
import uuid

from ankify.mcp.skill_tool import SKILL_TOOL_NAME

from .accounts import FIFTH, FOURTH, SIXTH
from .claude_code import Answer
from .conftest import NOTES_PER_APP_USER_PER_DAY
from .decks import convert, deck_link_in, is_mp3, read_deck, tsv_of

CONVERT_TOOL_NAME = "convert_TSV_to_Anki_deck"
EXTENSION_INPUT_TOOL_NAME = "get_new_input_from_Chrome_extension"

# The app user names both languages and the kind of cards. So the model has no reason
# to ask something before it builds the table.
TWO_WORDS = (
    "I am learning German, and I know English. Please make Anki cards for these two "
    "words: der Hund, die Katze. I want to learn each word in both directions."
)
AGREEMENT = "Looks good. Please create the deck."

_LANGUAGE_FILES = "references/language-specific-instructions"


def reference_files_read(answer: Answer) -> set[str]:
    return {
        file
        for call in answer.calls_of(SKILL_TOOL_NAME)
        for file in call.arguments.get("reference_files") or []
    }


def assert_the_skill_was_read_first(answer: Answer) -> None:
    first_call = answer.tool_calls[0]
    assert first_call.name == SKILL_TOOL_NAME
    assert not first_call.arguments.get("reference_files")
    assert not first_call.failed


async def test_ai_client_shows_the_table_first_and_makes_the_deck_after_the_agreement(
    real_speech, live_server, claude_code_of
):
    claude_code = await claude_code_of(FOURTH)

    table = await claude_code.answer_to(TWO_WORDS)

    assert_the_skill_was_read_first(table)
    # The skill names these files as a must: the note type and both languages.
    files = reference_files_read(table)
    assert f"{_LANGUAGE_FILES}/German.md" in files
    assert f"{_LANGUAGE_FILES}/English.md" in files
    assert files & {
        "references/note-type-basic.md",
        "references/note-type-basic-and-reversed.md",
    }
    assert not table.calls_of(CONVERT_TOOL_NAME), (
        "The skill asks for a review of the table before the deck"
    )
    assert "Hund" in table.text and "Katze" in table.text

    deck_answer = await claude_code.answer_to(AGREEMENT)

    [conversion] = deck_answer.calls_of(CONVERT_TOOL_NAME)
    assert not conversion.failed, conversion.result
    link = deck_link_in(conversion.result)
    assert link in deck_answer.text, "The app user did not get the link to the deck"
    async with live_server.http_client() as http:
        download = await http.get(link)
    assert download.status_code == 200
    deck = read_deck(download.content)
    texts_of_notes = [" ".join(fields) for fields in deck.notes]
    for word in ("der Hund", "die Katze"):
        assert any(word in texts for texts in texts_of_notes), word
    # One note for each word, or two when the model made a note for each direction.
    assert len(deck.notes) in (2, 4)
    for texts in texts_of_notes:
        assert texts.count("[sound:") == 2, texts
    assert all(is_mp3(audio) for audio in deck.audio.values())


async def test_ai_client_takes_the_words_from_the_chrome_extension(
    live_server, mcp_client_of, claude_code_of
):
    added_at = "2026-12-25T12:00:00.000Z"
    file = {
        "schema": 1,
        "written_at": added_at,
        "text_count": 2,
        "texts": [
            {"text": "der Regenschirm", "added_at": added_at},
            {"text": "die Brücke", "added_at": added_at},
        ],
    }
    async with mcp_client_of(FIFTH) as client, live_server.http_client() as http:
        uploaded = await http.put(
            f"{live_server.url}/extension-input/{uuid.uuid4()}/text-input",
            content=json.dumps(file),
            auth=client.transport.auth,
        )
    assert uploaded.status_code == 204
    claude_code = await claude_code_of(FIFTH)

    table = await claude_code.answer_to(
        "I added some German words in the Ankify Chrome extension. I know English. "
        "Please make Anki cards from them. I want to learn each word in both "
        "directions."
    )

    assert_the_skill_was_read_first(table)
    # A second call returns nothing new, so one call must be enough.
    [extension_input] = table.calls_of(EXTENSION_INPUT_TOOL_NAME)
    assert not extension_input.failed, extension_input.result
    assert "Regenschirm" in table.text and "Brücke" in table.text
    assert not table.calls_of(CONVERT_TOOL_NAME), (
        "The skill asks for a review of the table before the deck"
    )


async def test_ai_client_tells_the_app_user_that_no_notes_are_left_today(
    real_speech, mcp_client_of, claude_code_of
):
    async with mcp_client_of(SIXTH) as client:
        await convert(client, tsv_of(NOTES_PER_APP_USER_PER_DAY))
    claude_code = await claude_code_of(SIXTH)
    await claude_code.answer_to(TWO_WORDS)

    refusal = await claude_code.answer_to(AGREEMENT)

    # The server said that nothing is left today, so a second try makes no sense.
    [conversion] = refusal.calls_of(CONVERT_TOOL_NAME)
    assert conversion.failed
    assert "0 notes are left for this user today" in conversion.result
    assert ".apkg" not in refusal.text, "There is no deck, so there is no link"
    # The app user learns when it works again. The server says "00:00 UTC".
    assert re.search("00:00|midnight|tomorrow", refusal.text, re.IGNORECASE)
