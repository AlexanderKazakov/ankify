"""The app users of the public server."""

from uuid import UUID

import asyncpg


class AppUsers:
    def __init__(self, database: asyncpg.Pool) -> None:
        self._database = database

    async def find_or_create(
        self, *, sign_in_provider: str, provider_account_id: str, email: str
    ) -> UUID:
        """The id of the app user who owns this account. Stores the current email."""
        known = await self._database.fetchrow(
            """
            SELECT id, email FROM app_users
            WHERE sign_in_provider = $1 AND provider_account_id = $2
            """,
            sign_in_provider,
            provider_account_id,
        )
        if known is not None and known["email"] == email:
            return known["id"]
        # ON CONFLICT: the account is known, or a parallel request has just created it.
        return await self._database.fetchval(
            """
            INSERT INTO app_users (sign_in_provider, provider_account_id, email)
            VALUES ($1, $2, $3)
            ON CONFLICT (sign_in_provider, provider_account_id)
            DO UPDATE SET email = excluded.email
            RETURNING id
            """,
            sign_in_provider,
            provider_account_id,
            email,
        )
