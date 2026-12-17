import asyncio
from datetime import date

import pytest

from ankify import usage_limits
from ankify.app_users import AppUsers
from ankify.usage_limits import (
    DailyUsage,
    UsageLimitError,
    UsageLimits,
    check_deck_size,
)
from ankify.vocab_entry import VocabEntry


def _entries(count: int, front: str = "word") -> list[VocabEntry]:
    return [VocabEntry(front, "Wort", "English", "German") for _ in range(count)]


@pytest.fixture
async def app_user(database):
    return await AppUsers(database).find_or_create(
        sign_in_provider="test", provider_account_id="1", email="1@example.com"
    )


@pytest.fixture
async def other_app_user(database):
    return await AppUsers(database).find_or_create(
        sign_in_provider="test", provider_account_id="2", email="2@example.com"
    )


def test_deck_exactly_at_the_size_limits_passes():
    check_deck_size(_entries(100, front="ä" * 100), UsageLimits())


def test_deck_with_one_note_too_many_is_refused():
    with pytest.raises(UsageLimitError, match="101 notes.*limit is 100 notes per deck"):
        check_deck_size(_entries(101), UsageLimits())


@pytest.mark.parametrize("side", ["front", "back"])
def test_note_side_with_one_character_too_many_is_named(side):
    entries = _entries(3)
    setattr(entries[1], side, "ä" * 101)

    with pytest.raises(UsageLimitError, match=f"{side} side of note 2 has 101 char"):
        check_deck_size(entries, UsageLimits())


async def test_notes_of_one_app_user_per_day(database, app_user, other_app_user):
    usage = DailyUsage(database, UsageLimits())
    for _ in range(4):
        await usage.count_deck(app_user, notes=100, tts_characters=10)
    await usage.count_deck(app_user, notes=50, tts_characters=10)

    with pytest.raises(UsageLimitError, match="51 notes, and 50 notes are left"):
        await usage.count_deck(app_user, notes=51, tts_characters=10)

    # The refused deck did not count, so exactly 50 notes still fit.
    await usage.count_deck(app_user, notes=50, tts_characters=10)
    with pytest.raises(UsageLimitError, match="0 notes are left"):
        await usage.count_deck(app_user, notes=1, tts_characters=10)
    await usage.count_deck(other_app_user, notes=100, tts_characters=10)


async def test_tts_characters_of_all_app_users_per_day(
    database, app_user, other_app_user
):
    usage = DailyUsage(database, UsageLimits())
    await usage.count_deck(app_user, notes=1, tts_characters=600_000)

    with pytest.raises(UsageLimitError, match="server reached its text-to-speech"):
        await usage.count_deck(other_app_user, notes=1, tts_characters=400_001)

    await usage.count_deck(other_app_user, notes=1, tts_characters=400_000)


async def test_the_count_starts_again_on_the_next_day(database, app_user, monkeypatch):
    usage = DailyUsage(database, UsageLimits(tts_characters_of_all_per_day=10))
    monkeypatch.setattr(usage_limits, "_today", lambda: date(2026, 12, 17))
    await usage.count_deck(app_user, notes=500, tts_characters=10)
    with pytest.raises(UsageLimitError):
        await usage.count_deck(app_user, notes=1, tts_characters=1)

    monkeypatch.setattr(usage_limits, "_today", lambda: date(2026, 12, 18))

    await usage.count_deck(app_user, notes=500, tts_characters=10)


async def test_parallel_decks_cannot_pass_the_limit_together(database, app_user):
    usage = DailyUsage(database, UsageLimits(notes_per_app_user_per_day=60))

    results = await asyncio.gather(
        *(usage.count_deck(app_user, notes=40, tts_characters=1) for _ in range(5)),
        return_exceptions=True,
    )

    assert [type(result) for result in results].count(UsageLimitError) == 4
    assert await database.fetchval("SELECT sum(notes) FROM daily_usage") == 40
