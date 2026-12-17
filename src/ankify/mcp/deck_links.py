"""The links to the finished deck files on the public server.

A link works without sign-in, because the app user opens it in a browser or on a phone.
The random id in the file name protects it. After 24 hours the link stops working, and
the server deletes the file.
"""

import re
import time
from pathlib import Path

import fastmcp
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, Response

from ..logging import get_logger

LINK_LIFETIME_SECONDS = 24 * 60 * 60

# The file names that package_anki_deck gives to the deck files.
_DECK_FILE_NAME = re.compile(
    r"[A-Za-z0-9_-]+-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.apkg"
)

logger = get_logger("ankify.mcp.deck_links")


class DeckLinks:
    def __init__(self, decks_directory: Path, public_url: str) -> None:
        self._decks_directory = decks_directory
        self._public_url = public_url

    def link(self, deck_file: Path) -> str:
        return f"{self._public_url}/decks/{deck_file.name}"

    def find_file(self, file_name: str) -> Path | None:
        """The deck file of a link that still works."""
        # Only a file name without any path can match the pattern.
        if not _DECK_FILE_NAME.fullmatch(file_name):
            return None
        deck_file = self._decks_directory / file_name
        if not deck_file.is_file() or _is_too_old(deck_file):
            return None
        return deck_file

    def delete_old_files(self) -> None:
        if not self._decks_directory.is_dir():
            return
        for file in self._decks_directory.iterdir():
            if _DECK_FILE_NAME.fullmatch(file.name) and _is_too_old(file):
                file.unlink(missing_ok=True)
                logger.info("Deleted an old deck file")


def _is_too_old(file: Path) -> bool:
    return time.time() - file.stat().st_mtime > LINK_LIFETIME_SECONDS


def register_deck_download(server: fastmcp.FastMCP, deck_links: DeckLinks) -> None:
    @server.custom_route("/decks/{file_name}", methods=["GET"])
    async def download_deck(request: Request) -> Response:
        deck_file = deck_links.find_file(request.path_params["file_name"])
        if deck_file is None:
            raise HTTPException(
                status_code=404,
                detail="This deck link does not exist or is older than 24 hours.",
            )
        return FileResponse(
            deck_file,
            media_type="application/octet-stream",
            filename=deck_file.name,
            headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"},
        )
