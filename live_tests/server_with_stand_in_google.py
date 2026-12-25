"""Starts the public server as in production, with one change: the sign-in asks the
stand-in Google and not Google.

    uv run python -m live_tests.server_with_stand_in_google --stand-in-google http://127.0.0.1:8001

Everything else is the code of `ankify.mcp.ankify_public_server`. The settings come from
the ANKIFY__ environment variables, as in production.

In a container the server reaches the stand-in at another address than the browser of
the app user. `--stand-in-google-from-server` names that address.
"""

import argparse

import httpx
from fastmcp.server.auth.providers.google import GoogleTokenVerifier

from ankify.mcp import ankify_public_server
from ankify.mcp.sign_in import GoogleSignIn

from .stand_in_google import GOOGLE_HOSTS, SIGN_IN_PATH, TOKEN_PATH


class _ToStandInGoogle(httpx.AsyncBaseTransport):
    """Sends the requests for the Google hosts to the stand-in. Refuses other hosts."""

    def __init__(self, stand_in_url: str) -> None:
        self._stand_in = httpx.URL(stand_in_url)
        self._network = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host not in GOOGLE_HOSTS:
            raise httpx.ConnectError(
                f"The sign-in of the live server must not reach {request.url.host}"
            )
        request.url = request.url.copy_with(
            scheme=self._stand_in.scheme,
            host=self._stand_in.host,
            port=self._stand_in.port,
        )
        request.headers["Host"] = self._stand_in.netloc.decode("ascii")
        return await self._network.handle_async_request(request)

    async def aclose(self) -> None:
        await self._network.aclose()


def google_sign_in_at(
    stand_in_url: str, from_server: str | None = None
) -> type[GoogleSignIn]:
    """The sign-in class of the public server, with the addresses of the stand-in.

    The browser of the app user opens the sign-in page at `stand_in_url`. The server
    sends its own requests to `from_server`. Without it, both use `stand_in_url`.
    """
    from_server = from_server or stand_in_url

    class GoogleSignInAtStandIn(GoogleSignIn):
        def __init__(self, settings, public_url, database) -> None:
            super().__init__(settings, public_url, database)
            # FastMCP keeps the Google addresses in these three places. A new FastMCP
            # version can move them. Then these checks stop the server, so that it
            # never sends a test sign-in to Google.
            verifier = self._token_validator
            if (
                self._upstream_authorization_endpoint
                != "https://accounts.google.com/o/oauth2/v2/auth"
                or self._upstream_token_endpoint
                != "https://oauth2.googleapis.com/token"
                or not isinstance(verifier, GoogleTokenVerifier)
                or not isinstance(verifier._http_client, httpx.AsyncClient)
            ):
                raise RuntimeError(
                    "FastMCP keeps the Google addresses in another place now. "
                    "Change live_tests/server_with_stand_in_google.py."
                )
            self._upstream_authorization_endpoint = stand_in_url + SIGN_IN_PATH
            self._upstream_token_endpoint = from_server + TOKEN_PATH
            verifier._http_client = httpx.AsyncClient(
                transport=_ToStandInGoogle(from_server), timeout=10
            )

    return GoogleSignInAtStandIn


def main() -> None:
    parser = argparse.ArgumentParser(
        description="The public Ankify server with a stand-in for Google."
    )
    parser.add_argument(
        "--stand-in-google",
        required=True,
        help="The address of the stand-in Google, for example http://127.0.0.1:8001",
    )
    parser.add_argument(
        "--stand-in-google-from-server",
        help="The address of the stand-in Google for the requests of the server "
        "itself, when it differs. For example http://stand-in-google:8001",
    )
    arguments = parser.parse_args()
    from_server = arguments.stand_in_google_from_server
    ankify_public_server.GoogleSignIn = google_sign_in_at(
        arguments.stand_in_google.rstrip("/"),
        from_server.rstrip("/") if from_server else None,
    )
    ankify_public_server.main()


if __name__ == "__main__":
    main()
