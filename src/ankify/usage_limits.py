"""The limits of the public server. They protect its owner from high TTS costs."""

from datetime import UTC, date, datetime
from uuid import UUID

import asyncpg
from pydantic import BaseModel, Field

from .vocab_entry import VocabEntry

# Any number works, if it differs from the other lock ids of the server.
_USAGE_LOCK_ID = 4_711_002


class UsageLimits(BaseModel):
    """The values that the project owner decided on 2026-12-07."""

    characters_per_note_side: int = Field(default=100, ge=1)
    notes_per_deck: int = Field(default=100, ge=1)
    notes_per_app_user_per_day: int = Field(default=500, ge=1)
    # 15 USD at a price of 15 USD per 1 million characters.
    tts_characters_of_all_per_day: int = Field(default=1_000_000, ge=1)


class UsageLimitError(ValueError):
    """A deck does not fit into a limit. The text is for the AI client."""


def check_deck_size(entries: list[VocabEntry], limits: UsageLimits) -> None:
    if len(entries) > limits.notes_per_deck:
        raise UsageLimitError(
            f"The deck has {len(entries)} notes. The limit is {limits.notes_per_deck} "
            "notes per deck. Split the table into several decks with the same deck "
            "name. Anki puts them together."
        )
    for number, entry in enumerate(entries, start=1):
        for side, text in (("front", entry.front), ("back", entry.back)):
            if len(text) > limits.characters_per_note_side:
                raise UsageLimitError(
                    f"The {side} side of note {number} has {len(text)} characters. "
                    f"The limit is {limits.characters_per_note_side} characters per "
                    f"note side. Shorten this text: {text[:100]}..."
                )


class DailyUsage:
    """Counts the notes and the TTS characters of each day."""

    def __init__(self, database: asyncpg.Pool, limits: UsageLimits) -> None:
        self._database = database
        self._limits = limits

    async def count_deck(
        self, app_user_id: UUID, *, notes: int, tts_characters: int
    ) -> None:
        """Counts a deck, or raises UsageLimitError and counts nothing.

        Call it before the first TTS request of the deck.
        """
        today = _today()
        async with self._database.acquire() as connection, connection.transaction():
            # One deck after the other, so that two decks cannot use the same rest of
            # a limit. The end of the transaction opens the lock.
            await connection.execute("SELECT pg_advisory_xact_lock($1)", _USAGE_LOCK_ID)
            used = await connection.fetchrow(
                """
                SELECT
                    coalesce(sum(notes) FILTER (WHERE app_user_id = $2), 0)
                        AS notes_of_app_user,
                    coalesce(sum(tts_characters), 0) AS tts_characters_of_all
                FROM daily_usage
                WHERE day = $1
                """,
                today,
                app_user_id,
            )
            notes_limit = self._limits.notes_per_app_user_per_day
            notes_left = max(notes_limit - used["notes_of_app_user"], 0)
            if notes > notes_left:
                raise UsageLimitError(
                    f"The deck has {notes} notes, and {notes_left} notes are left for "
                    f"this user today. The limit is {notes_limit} notes per day. No "
                    "deck was created. The limit starts again at 00:00 UTC."
                )
            if (
                used["tts_characters_of_all"] + tts_characters
                > self._limits.tts_characters_of_all_per_day
            ):
                raise UsageLimitError(
                    "The public Ankify server reached its text-to-speech limit for "
                    "today. No deck was created. The limit starts again at 00:00 UTC."
                )
            await connection.execute(
                """
                INSERT INTO daily_usage (day, app_user_id, notes, tts_characters)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (day, app_user_id) DO UPDATE SET
                    notes = daily_usage.notes + excluded.notes,
                    tts_characters =
                        daily_usage.tts_characters + excluded.tts_characters
                """,
                today,
                app_user_id,
                notes,
                tts_characters,
            )


def _today() -> date:
    return datetime.now(UTC).date()
