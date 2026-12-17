"""The input of the Chrome extension on the public server, in its database.

The extension uploads the same JSON that it writes into files for the local server.
The rules for new items are the ones of the local server, see
`google_translate_saved.py` and `text_input.py`.
"""

import asyncio
import json
from typing import Literal, get_args
from uuid import UUID

import asyncpg

from .google_translate_saved import (
    NewPhrasesResult,
    parse_snapshot,
    select_new_phrases,
)
from .text_input import NewTextsResult, parse_text_input, select_new_texts

InputKind = Literal["google-translate", "text-input"]
INPUT_KINDS: tuple[InputKind, ...] = get_args(InputKind)

MAX_BROWSERS_PER_APP_USER = 10

# Claude accepts about 150,000 characters per tool answer. Both kinds together stay
# below that, also with the table around the phrases.
MAX_CHARACTERS_PER_KIND_AND_ANSWER = 50_000


class ExtensionInput:
    def __init__(self, database: asyncpg.Pool) -> None:
        self._database = database

    async def save(
        self, app_user_id: UUID, install_id: UUID, kind: InputKind, content: object
    ) -> None:
        """Replaces the earlier input of this kind from the same browser.

        Raises ValueError when the content does not have the format of the extension.
        """
        current_items = _items(kind, content)
        async with self._database.acquire() as connection, connection.transaction():
            await _lock_input_of(connection, app_user_id)
            # A browser without the extension can never disconnect. So a new browser
            # takes the place of the one that sent nothing for the longest time.
            await connection.execute(
                """
                DELETE FROM extension_input
                WHERE app_user_id = $1 AND install_id IN (
                    SELECT install_id FROM extension_input
                    WHERE app_user_id = $1 AND install_id <> $2
                    GROUP BY install_id
                    ORDER BY max(uploaded_at) DESC
                    OFFSET $3
                )
                """,
                app_user_id,
                install_id,
                MAX_BROWSERS_PER_APP_USER - 1,
            )
            returned = await connection.fetchval(
                """
                SELECT returned_items FROM extension_input
                WHERE app_user_id = $1 AND install_id = $2 AND kind = $3
                """,
                app_user_id,
                install_id,
                kind,
            )
            # An item that the app user deleted is forgotten. It is new when it comes
            # again.
            still_there = _decode_items(kind, returned or "[]") & current_items
            await connection.execute(
                """
                INSERT INTO extension_input
                    (app_user_id, install_id, kind, content, returned_items)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (app_user_id, install_id, kind) DO UPDATE SET
                    content = excluded.content,
                    returned_items = excluded.returned_items,
                    uploaded_at = now()
                """,
                app_user_id,
                install_id,
                kind,
                json.dumps(content),
                _encode_items(still_there),
            )

    async def delete(self, app_user_id: UUID, install_id: UUID) -> None:
        """Deletes everything that this browser uploaded."""
        await self._database.execute(
            "DELETE FROM extension_input WHERE app_user_id = $1 AND install_id = $2",
            app_user_id,
            install_id,
        )

    async def take_new(
        self, app_user_id: UUID
    ) -> tuple[NewPhrasesResult, NewTextsResult]:
        """Returns the items that were not returned before, and marks them as returned."""
        async with self._database.acquire() as connection, connection.transaction():
            await _lock_input_of(connection, app_user_id)
            rows = await connection.fetch(
                """
                SELECT install_id, kind, content, returned_items FROM extension_input
                WHERE app_user_id = $1 ORDER BY install_id, kind
                """,
                app_user_id,
            )
            # Large lists take a moment, so they get their own thread.
            phrases, texts, returned = await asyncio.to_thread(_select_new, rows)
            await connection.executemany(
                """
                UPDATE extension_input SET returned_items = $4
                WHERE app_user_id = $1 AND kind = $2 AND install_id = $3
                """,
                [(app_user_id, *marks) for marks in returned],
            )
        return phrases, texts


async def _lock_input_of(connection: asyncpg.Connection, app_user_id: UUID) -> None:
    """Uploads and tool calls of one app user wait for each other.

    Otherwise an upload could overwrite what a tool call marks as returned. The end of
    the transaction opens the lock.
    """
    await connection.execute(
        "SELECT FROM app_users WHERE id = $1 FOR UPDATE", app_user_id
    )


def _select_new(
    rows: list[asyncpg.Record],
) -> tuple[NewPhrasesResult, NewTextsResult, list[tuple[InputKind, UUID, str]]]:
    """The new items, and the returned items to store: (kind, install id, JSON)."""
    contents: dict[InputKind, dict[str, object]] = {k: {} for k in INPUT_KINDS}
    returned: dict[InputKind, dict[str, set]] = {k: {} for k in INPUT_KINDS}
    for row in rows:
        kind, browser = row["kind"], str(row["install_id"])
        contents[kind][browser] = json.loads(row["content"])
        returned[kind][browser] = _decode_items(kind, row["returned_items"])

    phrases, returned["google-translate"] = select_new_phrases(
        {
            browser: parse_snapshot(content, browser)
            for browser, content in contents["google-translate"].items()
        },
        returned["google-translate"],
        MAX_CHARACTERS_PER_KIND_AND_ANSWER,
    )
    texts, returned["text-input"] = select_new_texts(
        {
            browser: parse_text_input(content, browser)
            for browser, content in contents["text-input"].items()
        },
        returned["text-input"],
        MAX_CHARACTERS_PER_KIND_AND_ANSWER,
    )
    marks = [
        (kind, UUID(browser), _encode_items(items))
        for kind in INPUT_KINDS
        for browser, items in returned[kind].items()
    ]
    return phrases, texts, marks


def _items(kind: InputKind, content: object) -> set:
    """What identifies the items of an upload: a phrase row, or a text."""
    if kind == "google-translate":
        return {phrase.key for phrase in parse_snapshot(content, "of this upload")}
    return {item.text for item in parse_text_input(content, "of this upload")}


def _encode_items(items: set) -> str:
    return json.dumps(sorted(items))


def _decode_items(kind: InputKind, encoded: str) -> set:
    items = json.loads(encoded)
    if kind == "google-translate":
        return {tuple(item) for item in items}
    return set(items)
