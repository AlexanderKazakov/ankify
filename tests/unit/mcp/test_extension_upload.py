from uuid import UUID

import httpx
import pytest

from ankify.mcp.extension_upload import MAX_UPLOAD_BYTES

from .public_server_for_tests import (
    mcp_client,
    public_server_settings,
    running_public_server,
)

INSTALL_ID = UUID(int=7)
ORIGIN = {"Origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}


@pytest.fixture
async def address(monkeypatch, tmp_path, database):
    settings = public_server_settings(monkeypatch, tmp_path)
    async with running_public_server(settings, database) as address:
        yield address


@pytest.fixture
async def extension(address):
    """An HTTP client with the headers of the connected extension."""
    async with httpx.AsyncClient(
        base_url=address, headers={**ORIGIN, "Authorization": "Bearer token-of-owner"}
    ) as client:
        yield client


def _texts(*texts: str) -> dict:
    return {
        "schema": 1,
        "texts": [{"text": text, "added_at": "2026-12-01T10:00:00Z"} for text in texts],
    }


async def _new_input(address: str, app_user: str = "owner") -> str:
    async with mcp_client(address, app_user) as client:
        result = await client.call_tool("get_new_input_from_Chrome_extension", {})
    return result.data


async def test_upload_comes_back_once_through_the_tool(address, extension):
    phrase = {
        "source_language": "en",
        "target_language": "ru",
        "source_text": "cat",
        "target_text": "кошка",
        "saved_at": "2026-12-01T10:00:00Z",
    }
    uploads = {
        "text-input": _texts("Schadenfreude"),
        "google-translate": {"schema": 1, "rows": [phrase]},
    }
    for kind, content in uploads.items():
        answer = await extension.put(
            f"/extension-input/{INSTALL_ID}/{kind}", json=content
        )
        assert answer.status_code == 204, answer.text

    assert (await _new_input(address)).splitlines() == [
        "Google Translate saved phrases: 1 in 1 browser, 1 of them new, "
        "listed below oldest first.",
        "",
        "| Source language | Target language | Source text | Target text |",
        "|---|---|---|---|",
        "| English | Russian | cat | кошка |",
        "",
        "Texts added in the Chrome extension: 1 in 1 browser, 1 of them new, "
        "listed below oldest first.",
        "",
        "1. Schadenfreude",
    ]
    assert "none of them new" in await _new_input(address)
    assert "sent nothing for this user yet" in await _new_input(address, "other")


async def test_delete_removes_the_input_of_the_browser(address, extension, database):
    path = f"/extension-input/{INSTALL_ID}"
    await extension.put(f"{path}/text-input", json=_texts("a"))

    assert (await extension.delete(path)).status_code == 204

    assert await database.fetchval("SELECT count(*) FROM extension_input") == 0
    assert "sent nothing for this user yet" in await _new_input(address)


@pytest.mark.parametrize("token", [None, "Bearer invented"])
async def test_requests_without_a_valid_token_are_refused(address, database, token):
    headers = ORIGIN if token is None else {**ORIGIN, "Authorization": token}
    async with httpx.AsyncClient(base_url=address, headers=headers) as client:
        path = f"/extension-input/{INSTALL_ID}"
        upload = await client.put(f"{path}/text-input", json=_texts("a"))
        delete = await client.delete(path)

    assert (upload.status_code, delete.status_code) == (401, 401)
    assert await database.fetchval("SELECT count(*) FROM extension_input") == 0


async def test_wrong_uploads_are_refused(extension, database):
    async def status(path: str, content: bytes) -> int:
        answer = await extension.put(f"/extension-input/{path}", content=content)
        return answer.status_code

    assert await status(f"{INSTALL_ID}/text-input", b"not JSON") == 400
    assert await status(f"{INSTALL_ID}/text-input", b'{"schema": 1}') == 400
    assert await status(f"{INSTALL_ID}/other", b"{}") == 404
    assert await status("not-an-id/text-input", b"{}") == 404
    too_large = b" " * (MAX_UPLOAD_BYTES + 1)
    assert await status(f"{INSTALL_ID}/text-input", too_large) == 413
    assert await database.fetchval("SELECT count(*) FROM extension_input") == 0


async def test_long_list_says_how_many_are_left(address, extension):
    texts = [letter * 40_000 for letter in "ab"]
    await extension.put(
        f"/extension-input/{INSTALL_ID}/text-input", json=_texts(*texts)
    )

    first = await _new_input(address)

    assert "2 of them new" in first
    assert "The other 1 stay new" in first
    assert texts[1] in await _new_input(address)
