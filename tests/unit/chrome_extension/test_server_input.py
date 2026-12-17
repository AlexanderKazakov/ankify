import asyncio
from uuid import UUID, uuid4

import pytest

from ankify.app_users import AppUsers
from ankify.chrome_extension.google_translate_saved import format_markdown_table
from ankify.chrome_extension.server_input import (
    MAX_BROWSERS_PER_APP_USER,
    MAX_CHARACTERS_PER_KIND_AND_ANSWER,
    ExtensionInput,
)
from ankify.chrome_extension.text_input import format_markdown_list

LAPTOP = UUID(int=1)
WORK = UUID(int=2)


def _texts(*texts: str) -> dict:
    """An upload with these texts, the oldest one first."""
    return {
        "schema": 1,
        "texts": [
            {"text": text, "added_at": f"2026-12-01T10:{index:06}Z"}
            for index, text in enumerate(texts)
        ],
    }


def _phrases(*words: str) -> dict:
    return {
        "schema": 1,
        "account": "person@example.com",
        "rows": [
            {
                "source_language": "en",
                "target_language": "de",
                "source_text": word,
                "target_text": f"Wort {word}",
                "saved_at": f"2026-12-01T10:{index:06}Z",
            }
            for index, word in enumerate(words)
        ],
    }


@pytest.fixture
def extension_input(database) -> ExtensionInput:
    return ExtensionInput(database)


async def _new_app_user(database) -> UUID:
    return await AppUsers(database).find_or_create(
        sign_in_provider="test", provider_account_id=str(uuid4()), email="a@example.com"
    )


@pytest.fixture
async def app_user(database) -> UUID:
    return await _new_app_user(database)


async def _take_texts(extension_input: ExtensionInput, app_user: UUID) -> list[str]:
    _, texts = await extension_input.take_new(app_user)
    return [item.text for item in texts.new_texts]


async def test_new_items_are_returned_once(extension_input, app_user):
    await extension_input.save(app_user, LAPTOP, "text-input", _texts("one", "two"))
    await extension_input.save(
        app_user, LAPTOP, "google-translate", _phrases("cat", "dog")
    )

    phrases, texts = await extension_input.take_new(app_user)
    assert [phrase.source_text for phrase in phrases.new_phrases] == ["cat", "dog"]
    assert [item.text for item in texts.new_texts] == ["one", "two"]
    assert (phrases.snapshot_files, texts.text_input_files) == (1, 1)

    phrases, texts = await extension_input.take_new(app_user)
    assert (phrases.new_phrases, phrases.total_saved) == ([], 2)
    assert (texts.new_texts, texts.total_texts) == ([], 2)

    await extension_input.save(
        app_user, LAPTOP, "text-input", _texts("one", "two", "three")
    )
    assert await _take_texts(extension_input, app_user) == ["three"]


async def test_app_users_get_only_their_own_input(database, extension_input, app_user):
    other_app_user = await _new_app_user(database)
    # Both use the same install id, for example after a copied Chrome profile.
    await extension_input.save(app_user, LAPTOP, "text-input", _texts("mine"))
    await extension_input.save(other_app_user, LAPTOP, "text-input", _texts("other"))

    await extension_input.delete(app_user, LAPTOP)

    assert await _take_texts(extension_input, app_user) == []
    assert await _take_texts(extension_input, other_app_user) == ["other"]


async def test_same_text_in_two_browsers_is_returned_once(extension_input, app_user):
    await extension_input.save(app_user, LAPTOP, "text-input", _texts("same", "a"))
    await extension_input.save(app_user, WORK, "text-input", _texts("same", "b"))

    assert sorted(await _take_texts(extension_input, app_user)) == ["a", "b", "same"]
    assert await _take_texts(extension_input, app_user) == []


async def test_deleted_text_is_gone_and_is_new_when_added_again(
    database, extension_input, app_user
):
    await extension_input.save(app_user, LAPTOP, "text-input", _texts("one", "two"))
    await _take_texts(extension_input, app_user)

    await extension_input.save(app_user, LAPTOP, "text-input", _texts("two"))
    stored = await database.fetchrow("SELECT * FROM extension_input")
    assert "one" not in stored["content"] + stored["returned_items"]

    await extension_input.save(app_user, LAPTOP, "text-input", _texts("one", "two"))
    assert await _take_texts(extension_input, app_user) == ["one"]


async def test_two_calls_at_the_same_time_return_an_item_once(
    extension_input, app_user
):
    await extension_input.save(app_user, LAPTOP, "text-input", _texts("one"))

    answers = await asyncio.gather(
        *(_take_texts(extension_input, app_user) for _ in range(5))
    )

    assert sorted(answers) == [[], [], [], [], ["one"]]


async def test_long_list_comes_in_several_answers(extension_input, app_user):
    # Each text has two thirds of the limit, so one text fits into an answer.
    length = MAX_CHARACTERS_PER_KIND_AND_ANSWER * 2 // 3
    texts = [letter * length for letter in "abc"]
    await extension_input.save(app_user, LAPTOP, "text-input", _texts(*texts))

    left = []
    for expected in texts:
        _, result = await extension_input.take_new(app_user)
        assert [item.text for item in result.new_texts] == [expected]
        left.append(result.new_texts_left)

    assert left == [2, 1, 0]
    assert await _take_texts(extension_input, app_user) == []


async def test_wrong_format_is_refused_and_the_earlier_input_stays(
    extension_input, app_user
):
    await extension_input.save(app_user, LAPTOP, "text-input", _texts("one"))

    for wrong in ([], {}, {"schema": 2, "texts": []}, {"schema": 1, "texts": [1]}):
        with pytest.raises(ValueError):
            await extension_input.save(app_user, LAPTOP, "text-input", wrong)

    assert await _take_texts(extension_input, app_user) == ["one"]


async def test_special_characters_survive(extension_input, app_user):
    text = 'Größe 你好 🙂 "quote" \x00 \\u0041\nsecond line'
    await extension_input.save(app_user, LAPTOP, "text-input", _texts(text))

    assert await _take_texts(extension_input, app_user) == [text]
    assert await _take_texts(extension_input, app_user) == []


async def test_one_browser_more_replaces_the_one_with_the_oldest_upload(
    database, extension_input, app_user
):
    for number in range(MAX_BROWSERS_PER_APP_USER):
        browser = UUID(int=number)
        await extension_input.save(
            app_user, browser, "text-input", _texts(f"text {number}")
        )
        await extension_input.save(app_user, browser, "google-translate", _phrases("a"))
    # The browser 0 sends something again, so the browser 1 has the oldest upload.
    await extension_input.save(app_user, UUID(int=0), "text-input", _texts("text 0"))

    await extension_input.save(app_user, UUID(int=99), "text-input", _texts("new"))

    browsers = {
        row["install_id"].int
        for row in await database.fetch("SELECT install_id FROM extension_input")
    }
    assert browsers == {0, *range(2, MAX_BROWSERS_PER_APP_USER), 99}


async def test_upload_during_a_tool_call_does_not_bring_items_back(
    extension_input, app_user
):
    for _ in range(30):
        await extension_input.save(app_user, LAPTOP, "text-input", _texts("one"))
        first, *_ = await asyncio.gather(
            _take_texts(extension_input, app_user),
            extension_input.save(app_user, LAPTOP, "text-input", _texts("one")),
            extension_input.save(app_user, WORK, "google-translate", _phrases("a")),
        )
        assert first == ["one"]
        assert await _take_texts(extension_input, app_user) == []
        await extension_input.delete(app_user, LAPTOP)


async def test_answer_with_many_short_items_stays_below_the_limit(
    extension_input, app_user
):
    phrases = _phrases(*(f"w{number}" for number in range(6000)))
    texts = _texts(*(f"t{number}" for number in range(9000)))
    await extension_input.save(app_user, LAPTOP, "google-translate", phrases)
    await extension_input.save(app_user, LAPTOP, "text-input", texts)

    new_phrases, new_texts = await extension_input.take_new(app_user)

    table = format_markdown_table(new_phrases.new_phrases)
    lines = format_markdown_list(new_texts.new_texts)
    # 200: the two header lines of the table.
    limit = MAX_CHARACTERS_PER_KIND_AND_ANSWER
    assert limit * 0.9 < len(table) < limit + 200
    assert limit * 0.5 < len(lines) < limit
    assert new_phrases.new_phrases_left == 6000 - len(new_phrases.new_phrases)
