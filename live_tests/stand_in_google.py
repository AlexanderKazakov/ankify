"""A stand-in for Google in the live tests. It is not Google and it has no passwords.

The public server sends its sign-in requests to three Google hosts. The stand-in answers
all of them at one local address, at the same paths as Google:

- /o/oauth2/v2/auth        the sign-in page (accounts.google.com)
- /token                   code and refresh token against access token (oauth2.googleapis.com)
- /tokeninfo               the account of an access token (oauth2.googleapis.com)
- /oauth2/v2/userinfo      the profile of the account (www.googleapis.com)

The sign-in page shows one button per test account. A click signs this account in.

The tokens contain the account as readable text. So the stand-in can be restarted, and
the public server still finds the account of an old token, like with Google.

Google does not have the address /stand-in/state. A test changes there how long the
access tokens work, and it reads how many of them the stand-in gave for refresh tokens.
See `StandInGoogleRemote`.
"""

import base64
import hashlib
import html
import json
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

GOOGLE_HOSTS = ("accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com")
SIGN_IN_PATH = "/o/oauth2/v2/auth"
TOKEN_PATH = "/token"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"

# Google gives access tokens for one hour.
ACCESS_TOKEN_SECONDS_OF_GOOGLE = 3599

_STATE_PATH = "/stand-in/state"
_ACCESS_TOKEN_START = "stand-in-access-token."
_REFRESH_TOKEN_START = "stand-in-refresh-token."


@dataclass(frozen=True)
class StandInAccount:
    email: str
    account_id: str
    email_verified: bool = True


@dataclass(frozen=True)
class _Code:
    account: StandInAccount
    redirect_uri: str
    code_challenge: str | None


class StandInGoogle:
    """`client_id`, `client_secret` and `redirect_uri` are the values that the project
    owner would enter in the Google Cloud console."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        accounts: list[StandInAccount],
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._accounts = {account.email: account for account in accounts}
        self._codes: dict[str, _Code] = {}
        # A test can shorten this time.
        self.access_token_seconds = ACCESS_TOKEN_SECONDS_OF_GOOGLE
        # How often the public server got a new access token with a refresh token.
        self.refreshed_access_tokens = 0
        self.app = Starlette(
            routes=[
                Route(SIGN_IN_PATH, self._sign_in_page, methods=["GET"]),
                Route(SIGN_IN_PATH, self._sign_in, methods=["POST"]),
                Route(TOKEN_PATH, self._token, methods=["POST"]),
                Route("/tokeninfo", self._token_info, methods=["GET"]),
                Route("/oauth2/v2/userinfo", self._user_info, methods=["GET"]),
                Route(_STATE_PATH, self._state, methods=["GET"]),
                Route(_STATE_PATH, self._change_state, methods=["POST"]),
            ]
        )

    @contextmanager
    def running(self, port: int) -> Iterator[str]:
        """Runs the stand-in in a thread and gives its address."""
        server = uvicorn.Server(
            uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            if not thread.is_alive():
                raise RuntimeError(f"The stand-in Google did not start on port {port}")
            time.sleep(0.01)
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join()

    def serve(self, port: int) -> None:
        """Runs the stand-in until the process ends. In a container, the other
        containers and the published port must reach it, so it listens everywhere."""
        uvicorn.run(self.app, host="0.0.0.0", port=port, log_level="warning")

    # The sign-in page

    def _problem_of_sign_in_request(self, parameters) -> str | None:
        if parameters.get("client_id") != self._client_id:
            return "invalid_client: this OAuth client does not exist"
        if parameters.get("redirect_uri") != self._redirect_uri:
            return (
                "redirect_uri_mismatch: the OAuth client allows only "
                f"{self._redirect_uri}"
            )
        if parameters.get("response_type") != "code":
            return "unsupported_response_type: only `code` works"
        return None

    async def _sign_in_page(self, request: Request) -> Response:
        parameters = request.query_params
        if problem := self._problem_of_sign_in_request(parameters):
            return _error_page(problem)
        kept = "".join(
            f'<input type="hidden" name="{html.escape(name)}" '
            f'value="{html.escape(parameters[name])}">'
            for name in _KEPT_PARAMETERS
            if name in parameters
        )
        buttons = "".join(
            f'<button type="submit" name="account" value="{html.escape(email)}">'
            f"{html.escape(email)}</button>"
            for email in self._accounts
        )
        return HTMLResponse(
            _PAGE.format(
                body=(
                    "<h1>Stand-in Google</h1>"
                    "<p>This page replaces the Google sign-in in the live tests of "
                    "Ankify. It is not Google. Choose a test account.</p>"
                    f'<form method="post">{kept}{buttons}</form>'
                )
            )
        )

    async def _sign_in(self, request: Request) -> Response:
        form = await request.form()
        if problem := self._problem_of_sign_in_request(form):
            return _error_page(problem)
        account = self._accounts.get(str(form.get("account")))
        if account is None:
            return _error_page("This test account does not exist")
        code = f"stand-in-code-{secrets.token_urlsafe(16)}"
        challenge = form.get("code_challenge")
        if challenge and form.get("code_challenge_method") != "S256":
            return _error_page("invalid_request: only the challenge method S256 works")
        self._codes[code] = _Code(
            account=account,
            redirect_uri=str(form["redirect_uri"]),
            code_challenge=str(challenge) if challenge else None,
        )
        answer = {"code": code, "scope": f"email openid {EMAIL_SCOPE}"}
        if "state" in form:
            answer = {"state": str(form["state"]), **answer}
        return RedirectResponse(
            f"{form['redirect_uri']}?{urlencode(answer)}", status_code=302
        )

    # The requests of the public server

    async def _token(self, request: Request) -> Response:
        form = await request.form()
        if not self._is_the_client(request, form):
            return _oauth_error(401, "invalid_client")
        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            # Every code works one time.
            code = self._codes.pop(str(form.get("code")), None)
            if code is None or form.get("redirect_uri") != code.redirect_uri:
                return _oauth_error(400, "invalid_grant")
            if code.code_challenge and code.code_challenge != _challenge_of(
                str(form.get("code_verifier", ""))
            ):
                return _oauth_error(400, "invalid_grant")
            return JSONResponse(
                {
                    **self._new_access_token(code.account),
                    "refresh_token": _token_text(
                        _REFRESH_TOKEN_START, _account_data(code.account)
                    ),
                }
            )
        if grant_type == "refresh_token":
            data = _token_data(_REFRESH_TOKEN_START, str(form.get("refresh_token")))
            if data is None:
                return _oauth_error(400, "invalid_grant")
            self.refreshed_access_tokens += 1
            # Google does not send the refresh token again.
            return JSONResponse(self._new_access_token(StandInAccount(**data)))
        return _oauth_error(400, "unsupported_grant_type")

    def _is_the_client(self, request: Request, form) -> bool:
        """The client id and secret come in the header or in the form."""
        expected = (self._client_id, self._client_secret)
        header = request.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                decoded = base64.b64decode(header.removeprefix("Basic ")).decode()
            except ValueError:
                return False
            return tuple(decoded.split(":", 1)) == expected
        return (form.get("client_id"), form.get("client_secret")) == expected

    def _new_access_token(self, account: StandInAccount) -> dict[str, object]:
        data = {
            **_account_data(account),
            "expires_at": time.time() + self.access_token_seconds,
        }
        return {
            "access_token": _token_text(_ACCESS_TOKEN_START, data),
            "expires_in": self.access_token_seconds,
            "scope": f"openid {EMAIL_SCOPE}",
            "token_type": "Bearer",
        }

    async def _token_info(self, request: Request) -> Response:
        data = _valid_access_token_data(request.query_params.get("access_token", ""))
        if data is None:
            return _oauth_error(400, "invalid_token")
        return JSONResponse(
            {
                "azp": self._client_id,
                "aud": self._client_id,
                "sub": data["account_id"],
                "scope": f"openid {EMAIL_SCOPE}",
                "exp": str(int(data["expires_at"])),
                "expires_in": str(int(data["expires_at"] - time.time())),
                "email": data["email"],
                # Google sends this value as a text here.
                "email_verified": "true" if data["email_verified"] else "false",
            }
        )

    async def _user_info(self, request: Request) -> Response:
        header = request.headers.get("Authorization", "")
        data = _valid_access_token_data(header.removeprefix("Bearer "))
        if data is None:
            return _oauth_error(401, "invalid_token")
        return JSONResponse(
            {
                "id": data["account_id"],
                "email": data["email"],
                "verified_email": data["email_verified"],
                "picture": "",
            }
        )

    # The switches for the tests

    async def _state(self, request: Request) -> Response:
        return JSONResponse(
            {
                "access_token_seconds": self.access_token_seconds,
                "refreshed_access_tokens": self.refreshed_access_tokens,
            }
        )

    async def _change_state(self, request: Request) -> Response:
        self.access_token_seconds = int((await request.json())["access_token_seconds"])
        return await self._state(request)


class StandInGoogleRemote:
    """The switches of a running stand-in, for the tests. They work the same way for
    a stand-in in a thread and for one in a container."""

    def __init__(self, url: str) -> None:
        self._state_url = url + _STATE_PATH

    def set_access_token_seconds(self, seconds: int) -> None:
        answer = httpx.post(self._state_url, json={"access_token_seconds": seconds})
        answer.raise_for_status()

    def refreshed_access_tokens(self) -> int:
        """How often the public server got a new access token with a refresh token."""
        answer = httpx.get(self._state_url)
        answer.raise_for_status()
        return answer.json()["refreshed_access_tokens"]


_KEPT_PARAMETERS = (
    "client_id",
    "redirect_uri",
    "response_type",
    "state",
    "code_challenge",
    "code_challenge_method",
)

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Stand-in Google</title>
<style>
body {{ font-family: sans-serif; max-width: 30rem; margin: 3rem auto; padding: 0 1rem; }}
button {{ display: block; width: 100%; margin: 0.5rem 0; padding: 0.75rem; font-size: 1rem; }}
</style>
</head>
<body>{body}</body>
</html>"""


def _error_page(problem: str) -> HTMLResponse:
    body = f"<h1>Stand-in Google</h1><p>Error 400: {html.escape(problem)}</p>"
    return HTMLResponse(_PAGE.format(body=body), status_code=400)


def _oauth_error(status: int, error: str) -> JSONResponse:
    return JSONResponse({"error": error}, status_code=status)


def _account_data(account: StandInAccount) -> dict[str, object]:
    return {
        "email": account.email,
        "account_id": account.account_id,
        "email_verified": account.email_verified,
    }


def _token_text(start: str, data: dict[str, object]) -> str:
    return start + base64.urlsafe_b64encode(json.dumps(data).encode()).decode()


def _token_data(start: str, token: str) -> dict | None:
    if not token.startswith(start):
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(token.removeprefix(start)))
    except ValueError:
        return None


def _valid_access_token_data(token: str) -> dict | None:
    data = _token_data(_ACCESS_TOKEN_START, token)
    if data is None or data["expires_at"] <= time.time():
        return None
    return data


def _challenge_of(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")
