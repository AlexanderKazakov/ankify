"""Simulates Google and an MCP client for a complete OAuth sign-in without network."""

import base64
import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import httpx
import pytest

CLIENT_CALLBACK = "https://claude.ai/api/mcp/auth_callback"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"


@dataclass
class GoogleAccount:
    account_id: str
    email: str
    email_verified: str = "true"


class SimulatedGoogle:
    """Answers the requests that the public server sends to Google.

    The `account` is the one that signs in next.
    """

    def __init__(self, account: GoogleAccount) -> None:
        self.account = account
        self._account_of_token: dict[str, GoogleAccount] = {}

    def answer(self, request: httpx.Request) -> httpx.Response:
        address = f"{request.url.host}{request.url.path}"
        if address == "oauth2.googleapis.com/token":
            form = dict(parse_qsl(request.content.decode()))
            token = f"google-token-{secrets.token_hex(8)}"
            self._account_of_token[token] = self.account
            answer = {
                "access_token": token,
                "expires_in": 3599,
                "scope": f"openid {EMAIL_SCOPE}",
                "token_type": "Bearer",
            }
            if form["grant_type"] == "refresh_token":
                # Google does not send the refresh token again.
                assert form["refresh_token"] == "google-refresh-token"
            else:
                assert form["code"] == "google-code"
                answer["refresh_token"] = "google-refresh-token"
            return httpx.Response(200, json=answer)
        if address == "oauth2.googleapis.com/tokeninfo":
            account = self._account_of_token.get(request.url.params["access_token"])
            if account is None:
                return httpx.Response(400)
            return httpx.Response(
                200,
                json={
                    "aud": "test-client-id",
                    "sub": account.account_id,
                    "scope": f"openid {EMAIL_SCOPE}",
                    "expires_in": "3599",
                    "email": account.email,
                    "email_verified": account.email_verified,
                },
            )
        if address == "www.googleapis.com/oauth2/v2/userinfo":
            return httpx.Response(200, json={})
        raise AssertionError(f"Unexpected request to {address}")

    def replace_network(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """From now on no httpx client reaches the real network."""

        async def handle(transport, request: httpx.Request) -> httpx.Response:
            await request.aread()
            response = self.answer(request)
            response.request = request
            return response

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)


def _query(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


async def sign_in(
    browser: httpx.AsyncClient, *, action: str = "approve", verifier: str | None = None
) -> httpx.Response:
    """Runs all steps from the registration to the token request.

    `browser` is connected to the public server. Returns the answer with the token, or
    the redirect back to the MCP client when the app user did not approve.
    """
    metadata = (await browser.get("/.well-known/oauth-authorization-server")).json()
    assert "S256" in metadata["code_challenge_methods_supported"]
    registration = (
        await browser.post(
            metadata["registration_endpoint"],
            json={
                "client_name": "Claude",
                "redirect_uris": [CLIENT_CALLBACK],
                "token_endpoint_auth_method": "none",
            },
        )
    ).json()

    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode()).digest()
    authorize = await browser.get(
        metadata["authorization_endpoint"],
        params={
            "response_type": "code",
            "client_id": registration["client_id"],
            "redirect_uri": CLIENT_CALLBACK,
            "state": "state-of-claude",
            "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
            "code_challenge_method": "S256",
        },
    )
    assert authorize.status_code == 302, authorize.text

    confirmation_page = await browser.get(authorize.headers["Location"])
    assert confirmation_page.status_code == 200
    assert "Claude" in confirmation_page.text
    form = dict(
        re.findall(
            r'name="(txn_id|csrf_token)" value="([^"]+)"', confirmation_page.text
        )
    )
    confirmation = await browser.post(
        str(confirmation_page.url),
        content=urlencode({**form, "action": action}),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": str(browser.base_url).rstrip("/"),
        },
    )
    assert confirmation.status_code in (302, 303), confirmation.text
    if action != "approve":
        return confirmation

    google_page = confirmation.headers["Location"]
    assert google_page.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    google_request = _query(google_page)
    assert google_request["client_id"] == "test-client-id"
    back_from_google = await browser.get(
        google_request["redirect_uri"],
        params={"code": "google-code", "state": google_request["state"]},
    )
    assert back_from_google.status_code == 302, back_from_google.text
    back_to_client = back_from_google.headers["Location"]
    assert back_to_client.startswith(CLIENT_CALLBACK)
    assert _query(back_to_client)["state"] == "state-of-claude"

    return await browser.post(
        metadata["token_endpoint"],
        data={
            "grant_type": "authorization_code",
            "code": _query(back_to_client)["code"],
            "redirect_uri": CLIENT_CALLBACK,
            "client_id": registration["client_id"],
            "code_verifier": verifier or code_verifier,
        },
    )


async def list_tools(browser: httpx.AsyncClient, token: str | None) -> httpx.Response:
    """Sends one MCP request."""
    headers = {"Accept": "application/json, text/event-stream"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return await browser.post(
        "/mcp",
        content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
        headers={**headers, "Content-Type": "application/json"},
    )
