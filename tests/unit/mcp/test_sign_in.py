from contextlib import asynccontextmanager

import httpx
import pytest

from ankify.mcp.ankify_public_server import create_http_app
from ankify.mcp.sign_in import GoogleSignIn, delete_old_sign_in_data

from .google_for_tests import (
    CLIENT_CALLBACK,
    GoogleAccount,
    SimulatedGoogle,
    list_tools,
    sign_in,
)
from .public_server_for_tests import OWNER_EMAIL, PUBLIC_URL, public_server_settings


@pytest.fixture
def settings(monkeypatch, tmp_path):
    return public_server_settings(monkeypatch, tmp_path)


@pytest.fixture
def google(monkeypatch) -> SimulatedGoogle:
    google = SimulatedGoogle(GoogleAccount("1001", OWNER_EMAIL))
    google.replace_network(monkeypatch)
    return google


@asynccontextmanager
async def _server(settings, database):
    """Starts a new public server. Gives a browser that is connected to it."""
    app = create_http_app(
        settings,
        database,
        GoogleSignIn(settings.sign_in, settings.public_server.origin, database),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url=PUBLIC_URL
        ) as browser,
    ):
        yield browser


async def _emails(database) -> list[str]:
    return [row["email"] for row in await database.fetch("SELECT email FROM app_users")]


async def test_request_without_a_valid_token_gets_401_and_the_metadata_address(
    settings, database, google
):
    metadata_url = f"{PUBLIC_URL}/.well-known/oauth-protected-resource/mcp"
    async with _server(settings, database) as browser:
        for token in (None, "invented-token"):
            refused = await list_tools(browser, token)

            assert refused.status_code == 401
            assert metadata_url in refused.headers["WWW-Authenticate"]
        metadata = (await browser.get(metadata_url)).json()

    assert metadata["resource"] == f"{PUBLIC_URL}/mcp"
    assert [url.rstrip("/") for url in metadata["authorization_servers"]] == [
        PUBLIC_URL
    ]


async def test_account_on_the_list_signs_in_and_uses_the_tools(
    settings, database, google
):
    async with _server(settings, database) as browser:
        token = (await sign_in(browser)).json()["access_token"]
        tools = await list_tools(browser, token)

    assert tools.status_code == 200
    assert "convert_TSV_to_Anki_deck" in tools.text
    assert await _emails(database) == [OWNER_EMAIL]


async def test_two_sign_ins_of_one_account_are_one_app_user(settings, database, google):
    async with _server(settings, database) as browser:
        for email in (OWNER_EMAIL, "Second@Example.com"):
            # The account gets a new email address before the second sign-in.
            google.account = GoogleAccount("1001", email)
            token = (await sign_in(browser)).json()["access_token"]
            assert (await list_tools(browser, token)).status_code == 200

    assert await _emails(database) == ["second@example.com"]


@pytest.mark.parametrize(
    "account",
    [
        GoogleAccount("2002", "stranger@example.com"),
        GoogleAccount("2002", OWNER_EMAIL, email_verified="false"),
    ],
    ids=["not-on-the-list", "email-not-confirmed"],
)
async def test_other_accounts_are_refused(settings, database, google, account):
    google.account = account
    async with _server(settings, database) as browser:
        token = (await sign_in(browser)).json()["access_token"]
        refused = await list_tools(browser, token)

    assert refused.status_code == 401
    assert await _emails(database) == []


async def test_client_gets_no_access_when_the_app_user_refuses(
    settings, database, google
):
    async with _server(settings, database) as browser:
        back_to_client = await sign_in(browser, action="deny")

    assert "error=access_denied" in back_to_client.headers["Location"]
    assert "code=" not in back_to_client.headers["Location"]


async def test_stolen_code_is_useless_without_the_pkce_secret(
    settings, database, google
):
    async with _server(settings, database) as browser:
        answer = await sign_in(browser, verifier="x" * 64)

    assert answer.status_code == 401
    assert answer.json()["error"] == "invalid_grant"


async def test_sign_in_survives_a_restart(settings, database, google):
    async with _server(settings, database) as browser:
        token = (await sign_in(browser)).json()["access_token"]

    async with _server(settings, database) as browser:
        assert (await list_tools(browser, token)).status_code == 200


async def test_refresh_token_gives_a_new_access_token(settings, database, google):
    async with _server(settings, database) as browser:
        first = (await sign_in(browser)).json()
        registered = await database.fetchval(
            "SELECT key FROM oauth_data WHERE collection LIKE '%clients%'"
        )
        second = (
            await browser.post(
                "/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": first["refresh_token"],
                    "client_id": registered,
                },
            )
        ).json()

        assert second["access_token"] != first["access_token"]
        assert (await list_tools(browser, second["access_token"])).status_code == 200

    assert await _emails(database) == [OWNER_EMAIL]


async def test_stored_oauth_data_is_encrypted(settings, database, google):
    async with _server(settings, database) as browser:
        token = (await sign_in(browser)).json()["access_token"]

    stored = str(await database.fetch("SELECT * FROM oauth_data"))
    assert "__encrypted_data__" in stored
    assert "google-token" not in stored
    assert "google-refresh-token" not in stored
    assert token not in stored


async def test_expired_oauth_data_is_deleted(settings, database, google):
    # Before the first sign-in the table does not exist.
    await delete_old_sign_in_data(database)
    async with _server(settings, database) as browser:
        await sign_in(browser)
    all_rows = await database.fetchval("SELECT count(*) FROM oauth_data")
    await database.execute(
        "UPDATE oauth_data SET expires_at = now() - interval '1 second' "
        "WHERE collection LIKE '%jti%'"
    )

    await delete_old_sign_in_data(database)

    assert 0 < await database.fetchval("SELECT count(*) FROM oauth_data") < all_rows


async def test_registration_stays_only_after_a_sign_in(settings, database, google):
    async def registrations() -> int:
        return await database.fetchval(
            "SELECT count(*) FROM oauth_data WHERE collection LIKE '%clients%'"
        )

    async with _server(settings, database) as browser:
        token = (await sign_in(browser)).json()["access_token"]
        unused = await browser.post(
            "/register", json={"client_name": "x", "redirect_uris": [CLIENT_CALLBACK]}
        )
        assert unused.status_code == 201

        await delete_old_sign_in_data(database)
        assert await registrations() == 2

        await database.execute(
            "UPDATE oauth_data SET created_at = created_at - interval '61 minutes'"
        )
        await delete_old_sign_in_data(database)
        assert await registrations() == 1
        assert (await list_tools(browser, token)).status_code == 200


async def test_long_registration_is_refused(settings, database, google):
    async with _server(settings, database) as browser:
        refused = await browser.post(
            "/register",
            json={"client_name": "x" * 10_000, "redirect_uris": [CLIENT_CALLBACK]},
        )

    assert refused.status_code == 400
    assert refused.json()["error"] == "invalid_client_metadata"
