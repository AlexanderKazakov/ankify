"""The test accounts of the live tests, and the stand-in Google that knows them.

A container of the live tests imports this file. So it must not import something that
only the tests have, like pytest or Playwright.
"""

from .stand_in_google import StandInAccount, StandInGoogle

OWNER = "owner@example.com"
SECOND = "second@example.com"
THIRD = "third@example.com"
# Only the journeys with a real AI model use these three. Each journey has its own
# account, so the notes and the extension input of another test do not change what
# the model sees.
FOURTH = "fourth@example.com"
FIFTH = "fifth@example.com"
SIXTH = "sixth@example.com"
# On the list of the server, but Google did not confirm the email address.
UNCONFIRMED = "unconfirmed@example.com"
# Not on the list of the server.
STRANGER = "stranger@example.com"

# The value of the setting ANKIFY__SIGN_IN__ALLOWED_EMAILS.
ALLOWED_EMAILS = ", ".join([OWNER, SECOND, THIRD, FOURTH, FIFTH, SIXTH, UNCONFIRMED])

GOOGLE_CLIENT_ID = "live-test-client-id"
GOOGLE_CLIENT_SECRET = "live-test-client-secret"


def stand_in_google_for(public_server_url: str) -> StandInGoogle:
    """The stand-in Google for the public server at this address."""
    return StandInGoogle(
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        redirect_uri=f"{public_server_url}/auth/callback",
        accounts=[
            StandInAccount(OWNER, "stand-in-account-1"),
            StandInAccount(SECOND, "stand-in-account-2"),
            StandInAccount(THIRD, "stand-in-account-3"),
            StandInAccount(UNCONFIRMED, "stand-in-account-4", email_verified=False),
            StandInAccount(STRANGER, "stand-in-account-5"),
            StandInAccount(FOURTH, "stand-in-account-6"),
            StandInAccount(FIFTH, "stand-in-account-7"),
            StandInAccount(SIXTH, "stand-in-account-8"),
        ],
    )
