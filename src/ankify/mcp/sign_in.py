"""The sign-in on the public server.

This module is the only place that knows the sign-in provider. It puts the id of the
app user into the access token data, and the rest of the code reads only that id.
"""

from uuid import UUID

import asyncpg
import httpx
from cryptography.fernet import Fernet
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.jwt_issuer import derive_jwt_key
from fastmcp.server.auth.providers.google import GoogleProvider
from fastmcp.server.dependencies import get_access_token
from key_value.aio.stores.postgresql import PostgreSQLStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AuthorizationCode, RegistrationError
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request

from ..app_users import AppUsers
from ..logging import get_logger
from .public_server_settings import PublicServerSignIn

_APP_USER_ID_CLAIM = "ankify_app_user_id"
_OAUTH_DATA_TABLE = "oauth_data"
# The collection name that FastMCP gives to the registrations of MCP clients.
_REGISTRATIONS = "mcp-oauth-proxy-clients"

# Everybody can register an MCP client without sign-in. These two limits prevent that
# registrations fill the disk. A normal registration has less than 1,000 characters,
# and the sign-in follows it in a few minutes.
MAX_REGISTRATION_CHARACTERS = 8_000
HOURS_TO_USE_A_REGISTRATION = 1

logger = get_logger("ankify.mcp.sign_in")


class GoogleSignIn(GoogleProvider):
    """Sign-in with a Google account, only for the accounts from the settings."""

    def __init__(
        self, settings: PublicServerSignIn, public_url: str, database: asyncpg.Pool
    ) -> None:
        client_secret = settings.google_client_secret.get_secret_value()
        super().__init__(
            client_id=settings.google_client_id,
            client_secret=client_secret,
            base_url=public_url,
            required_scopes=["openid", "email"],
            client_storage=FernetEncryptionWrapper(
                key_value=PostgreSQLStore(pool=database, table_name=_OAUTH_DATA_TABLE),
                fernet=Fernet(
                    derive_jwt_key(
                        high_entropy_material=client_secret,
                        salt="ankify-oauth-data-encryption-key",
                    )
                ),
                # After a change of the client secret the old data is like missing
                # data, and the app users sign in again.
                raise_on_decryption_error=False,
            ),
            http_client=httpx.AsyncClient(timeout=10),
        )
        self._allowed_emails = settings.allowed_email_set()
        self._app_users = AppUsers(database)
        self._database = database

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if len(client_info.model_dump_json()) > MAX_REGISTRATION_CHARACTERS:
            raise RegistrationError(
                "invalid_client_metadata", "The registration is too long"
            )
        await super().register_client(client_info)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        """The last step of a sign-in. From now on the registration is kept."""
        tokens = await super().exchange_authorization_code(client, authorization_code)
        await self._database.execute(
            "INSERT INTO used_oauth_clients (client_id) VALUES ($1) "
            "ON CONFLICT DO NOTHING",
            client.client_id,
        )
        return tokens

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Runs for every MCP request. None means that the request gets status 401."""
        access_token = await super().load_access_token(token)
        if access_token is None:
            return None
        claims = access_token.claims
        # Google sends this value as a text in one answer and as a boolean in another.
        email_is_confirmed = str(claims.get("email_verified")).lower() == "true"
        email = (claims.get("email") or "").lower()
        if not email_is_confirmed or email not in self._allowed_emails:
            logger.warning("Refused an account that is not on the list")
            return None
        app_user_id = await self._app_users.find_or_create(
            sign_in_provider="google",
            provider_account_id=claims["sub"],
            email=email,
        )
        return with_app_user_id(access_token, app_user_id)


def with_app_user_id(access_token: AccessToken, app_user_id: UUID) -> AccessToken:
    return access_token.model_copy(
        update={"claims": {**access_token.claims, _APP_USER_ID_CLAIM: str(app_user_id)}}
    )


def app_user_id_of(access_token: AccessToken) -> UUID:
    return UUID(access_token.claims[_APP_USER_ID_CLAIM])


def current_app_user_id() -> UUID:
    """The app user who sent the current MCP request."""
    access_token = get_access_token()
    if access_token is None:
        raise RuntimeError("This request has no signed-in app user")
    return app_user_id_of(access_token)


def app_user_id_of_request(request: Request) -> UUID | None:
    """The app user who sent a request to an address outside of MCP.

    FastMCP checks the access token of every request. But only for MCP it refuses a
    request without a valid token. Here the result is None.
    """
    user = request.scope.get("user")
    if not isinstance(user, AuthenticatedUser):
        return None
    return app_user_id_of(user.access_token)


async def delete_old_sign_in_data(database: asyncpg.Pool) -> None:
    """Deletes expired rows and the registrations that nobody used for a sign-in.

    The store ignores expired rows but never deletes them.
    """
    # The store creates its table at the first sign-in.
    if await database.fetchval("SELECT to_regclass($1)", _OAUTH_DATA_TABLE):
        await database.execute(
            f"DELETE FROM {_OAUTH_DATA_TABLE} WHERE expires_at < now()"
        )
        await database.execute(
            f"""
            DELETE FROM {_OAUTH_DATA_TABLE} AS registration
            WHERE collection = $1
                AND created_at < now() - make_interval(hours => $2)
                AND NOT EXISTS (
                    SELECT FROM used_oauth_clients AS used
                    WHERE used.client_id = registration.key
                )
            """,
            _REGISTRATIONS,
            HOURS_TO_USE_A_REGISTRATION,
        )
