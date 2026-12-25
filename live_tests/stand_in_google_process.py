"""Runs the stand-in Google with the test accounts as a process of its own.

    python -m live_tests.stand_in_google_process --public-server https://mcp.localhost:8443 --port 8001

The production containers of the live tests start it in a container, see
live_tests/compose.yaml. The other live tests run the stand-in in a thread.
"""

import argparse

from .accounts import stand_in_google_for


def main() -> None:
    parser = argparse.ArgumentParser(
        description="The stand-in Google of the Ankify live tests."
    )
    parser.add_argument(
        "--public-server",
        required=True,
        help="The address of the public server, for example https://mcp.localhost:8443",
    )
    parser.add_argument("--port", type=int, required=True)
    arguments = parser.parse_args()
    stand_in_google_for(arguments.public_server.rstrip("/")).serve(arguments.port)


if __name__ == "__main__":
    main()
