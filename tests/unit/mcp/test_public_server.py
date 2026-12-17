import asyncio
import os
import re
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from ankify.mcp.ankify_public_server import create_http_app
from ankify.mcp.deck_links import LINK_LIFETIME_SECONDS, DeckLinks
from ankify.mcp.public_server_settings import (
    PublicServerSettings,
    SettingsError,
    read_public_server_settings,
)

from ..tts.fake_tts import FakeTTSClient, use_fake_tts_client
from .public_server_for_tests import (
    PUBLIC_URL,
    SignInForTests,
    free_port,
    mcp_client,
    public_server_settings,
    running_public_server,
)


@pytest.fixture
def settings(monkeypatch, tmp_path) -> PublicServerSettings:
    return public_server_settings(monkeypatch, tmp_path)


@pytest.fixture
def fake_tts(monkeypatch) -> FakeTTSClient:
    client = FakeTTSClient()
    use_fake_tts_client(monkeypatch, client)
    return client


@pytest.fixture
async def browser(settings, database):
    """An HTTP client without sign-in that is connected to the public server."""
    app = create_http_app(settings, database, SignInForTests(database))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url=PUBLIC_URL
    ) as client:
        yield client


def _tsv(notes: int) -> str:
    return "\n".join(f"word {i}\tWort {i}\tEnglish\tGerman" for i in range(notes))


async def _convert(client: Client, tsv: str = "word\tWort\tEnglish\tGerman") -> str:
    result = await client.call_tool(
        "convert_TSV_to_Anki_deck",
        {"tsv_vocabulary": tsv, "note_type": "basic", "deck_name": "My Deck"},
    )
    return result.data


async def test_tools_of_the_public_server(settings, database, fake_tts):
    async with running_public_server(settings, database) as address:
        async with mcp_client(address) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}

    assert set(tools) == {
        "read_vocabulary_builder_skill",
        "convert_TSV_to_Anki_deck",
        "get_new_input_from_Chrome_extension",
    }
    description = tools["convert_TSV_to_Anki_deck"].description
    assert "HTTPS link" in description
    assert "24 hours" in description
    assert "Downloads folder" not in description
    assert "at most 100 characters per note side" in description
    assert "at most 100 notes per deck" in description


async def test_convert_tool_returns_a_link_that_downloads_the_deck(
    settings, database, fake_tts, tmp_path
):
    async with running_public_server(settings, database) as address:
        async with mcp_client(address) as client:
            link = await _convert(client)
        async with httpx.AsyncClient() as client:
            download = await client.get(link.replace(PUBLIC_URL, address))

    assert re.fullmatch(
        re.escape(PUBLIC_URL) + r"/decks/My_Deck-[0-9a-f-]{36}\.apkg", link
    )
    [deck_file] = tmp_path.iterdir()
    assert download.status_code == 200
    assert download.content == deck_file.read_bytes()
    assert deck_file.name in download.headers["Content-Disposition"]
    assert "attachment" in download.headers["Content-Disposition"]


async def _counted_notes(database) -> int:
    return await database.fetchval("SELECT coalesce(sum(notes), 0) FROM daily_usage")


async def test_refused_deck_sends_no_tts_request_and_does_not_count(
    settings, database, fake_tts
):
    long_side = f"{'x' * 101}\tWort\tEnglish\tGerman"
    unknown_language = "word\tWort\tEnglish\tKlingon"
    async with running_public_server(settings, database) as address:
        async with mcp_client(address) as client:
            for tsv, message in [
                (_tsv(101), "limit is 100 notes per deck"),
                (long_side, "limit is 100 characters per note side"),
                (unknown_language, "klingon"),
                ("only one cell", "no valid row"),
            ]:
                with pytest.raises(ToolError, match=message):
                    await _convert(client, tsv=tsv)

    assert fake_tts.requested == []
    assert await _counted_notes(database) == 0


async def test_daily_limit_belongs_to_one_app_user(
    monkeypatch, database, fake_tts, tmp_path
):
    settings = public_server_settings(
        monkeypatch, tmp_path, USAGE_LIMITS__NOTES_PER_APP_USER_PER_DAY="5"
    )
    async with running_public_server(settings, database) as address:
        async with mcp_client(address, "one") as one, mcp_client(address, "two") as two:
            await _convert(one, _tsv(4))
            with pytest.raises(ToolError, match="1 notes are left for this user today"):
                await _convert(one, _tsv(2))
            await _convert(two, _tsv(5))

    assert await _counted_notes(database) == 9


async def test_failed_deck_counts(settings, database, monkeypatch):
    use_fake_tts_client(monkeypatch, FakeTTSClient(failing_texts=frozenset({"word 3"})))
    async with running_public_server(settings, database) as address:
        async with mcp_client(address) as client:
            with pytest.raises(ToolError, match="No audio for the english text"):
                await _convert(client, _tsv(10))

    assert await _counted_notes(database) == 10


async def test_internal_error_is_hidden_from_the_app_user(settings, database, fake_tts):
    await database.execute("ALTER TABLE daily_usage RENAME TO secret_table_name")
    async with running_public_server(settings, database) as address:
        async with mcp_client(address) as client:
            with pytest.raises(ToolError) as error:
                await _convert(client)

    assert "daily_usage" not in str(error.value)
    assert str(error.value) == "Error calling tool 'convert_TSV_to_Anki_deck'"


async def test_client_keeps_working_after_a_restart_of_the_server(
    settings, database, fake_tts
):
    port = free_port()
    async with running_public_server(settings, database, port=port) as address:
        client = mcp_client(address)
        await client.__aenter__()
        await _convert(client)
    async with running_public_server(settings, database, port=port):
        assert (await _convert(client)).startswith(PUBLIC_URL)
        await client.__aexit__(None, None, None)


async def test_deck_of_100_notes_finishes_in_under_60_seconds(
    settings, database, monkeypatch
):
    # A real Azure request takes about 0.5 seconds. To keep the test short, the fake
    # request and the time limit are both 5 times shorter.
    use_fake_tts_client(monkeypatch, FakeTTSClient(seconds_per_request=0.1))

    async with running_public_server(settings, database) as address:
        async with mcp_client(address) as client:
            start = time.monotonic()
            await _convert(client, _tsv(100))

    assert time.monotonic() - start < 60 / 5


async def test_foreign_host_and_foreign_website_are_rejected(browser):
    foreign_host = await browser.post("/mcp", headers={"Host": "attacker.example"})
    foreign_website = await browser.post(
        "/mcp", headers={"Origin": "https://attacker.example"}
    )

    assert foreign_host.status_code == 421
    assert foreign_website.status_code == 403


def _deck_file(directory: Path, age_seconds: float) -> Path:
    deck_file = directory / f"Deck-{uuid4()}.apkg"
    deck_file.write_bytes(b"deck")
    created_at = time.time() - age_seconds
    os.utime(deck_file, (created_at, created_at))
    return deck_file


async def test_deck_link_works_for_24_hours_and_only_for_decks(browser, tmp_path):
    fresh = _deck_file(tmp_path, age_seconds=LINK_LIFETIME_SECONDS - 60)
    old = _deck_file(tmp_path, age_seconds=LINK_LIFETIME_SECONDS + 60)
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")

    async def status(file_name: str) -> int:
        return (await browser.get(f"/decks/{file_name}")).status_code

    assert await status(fresh.name) == 200
    assert await status(old.name) == 404
    assert await status(f"Deck-{uuid4()}.apkg") == 404
    assert await status("secret.txt") == 404
    assert await status("..%2Fsecret.txt") == 404
    assert await status(f"..%2F{tmp_path.name}%2F{fresh.name}") == 404
    assert await status("") == 404


async def test_old_deck_files_are_deleted_when_the_server_starts(
    settings, database, fake_tts, tmp_path
):
    fresh = _deck_file(tmp_path, age_seconds=60)
    old = _deck_file(tmp_path, age_seconds=25 * 60 * 60)

    async with running_public_server(settings, database):
        for _ in range(100):
            if not old.exists():
                break
            await asyncio.sleep(0.01)

    assert not old.exists()
    assert fresh.exists()


def test_deletion_touches_only_deck_files(tmp_path):
    other_file = tmp_path / "notes.txt"
    other_file.write_text("keep", encoding="utf-8")
    os.utime(other_file, (0, 0))

    DeckLinks(tmp_path, PUBLIC_URL).delete_old_files()
    DeckLinks(tmp_path / "missing", PUBLIC_URL).delete_old_files()

    assert other_file.exists()


def test_server_listens_only_on_the_own_computer_by_default(settings):
    assert settings.public_server.listen_address == "127.0.0.1"


def test_public_server_ignores_aws_keys(settings, monkeypatch):
    monkeypatch.setenv("ANKIFY__PROVIDERS__AWS__ACCESS_KEY_ID", "aws-key")

    assert set(type(read_public_server_settings().providers).model_fields) == {"azure"}


@pytest.mark.parametrize(
    "missing",
    [
        "ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY",
        "ANKIFY__PUBLIC_SERVER__URL",
        "ANKIFY__PUBLIC_SERVER__DECKS_DIRECTORY",
        "ANKIFY__DATABASE__URL",
        "ANKIFY__SIGN_IN__GOOGLE_CLIENT_ID",
        "ANKIFY__SIGN_IN__GOOGLE_CLIENT_SECRET",
        "ANKIFY__SIGN_IN__ALLOWED_EMAILS",
    ],
)
def test_missing_setting_is_named(settings, monkeypatch, missing):
    monkeypatch.delenv(missing)

    with pytest.raises(SettingsError, match=f"{missing}: Field required"):
        read_public_server_settings()


def test_wrong_setting_is_named_without_secret_values(settings, monkeypatch):
    monkeypatch.setenv("ANKIFY__TTS__MAX_PARALLEL_REQUESTS", "many")

    with pytest.raises(SettingsError) as error:
        read_public_server_settings()

    assert "ANKIFY__TTS__MAX_PARALLEL_REQUESTS" in str(error.value)
    assert "test-key" not in str(error.value)


def test_empty_list_of_accounts_is_rejected(settings, monkeypatch):
    monkeypatch.setenv("ANKIFY__SIGN_IN__ALLOWED_EMAILS", " , ")

    with pytest.raises(SettingsError, match="ANKIFY__SIGN_IN__ALLOWED_EMAILS"):
        read_public_server_settings()


def test_setting_without_a_value_is_like_a_missing_setting(settings, monkeypatch):
    monkeypatch.setenv("ANKIFY__TTS__MAX_PARALLEL_REQUESTS", "")
    assert read_public_server_settings().tts.max_parallel_requests is None

    monkeypatch.setenv("ANKIFY__DATABASE__URL", "")
    with pytest.raises(SettingsError, match="ANKIFY__DATABASE__URL: Field required"):
        read_public_server_settings()


async def test_health_check_needs_the_database(browser, database):
    assert (await browser.get("/health")).status_code == 200

    await database.close()

    broken = await browser.get("/health")
    assert broken.status_code == 503
    assert broken.text == "The database does not answer"
