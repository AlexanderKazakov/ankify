"""What the local server and the public server have in common."""

import base64
import logging
from importlib import resources
from typing import Any

import fastmcp
from fastmcp.utilities.logging import configure_logging
from mcp.types import Icon

from .skill_tool import SKILL_TOOL_NAME, register_skill_tool


def configure_server_logging() -> None:
    """Sends the logs of ankify and FastMCP through the log output of FastMCP."""
    for logger_name in ("ankify", "fastmcp"):
        configure_logging(level="INFO", logger=logging.getLogger(logger_name))


def _server_icon() -> Icon:
    """The Ankify logo as a data URI. MCP clients show it next to the server name."""
    png_bytes = (
        resources.files("ankify.resources")
        .joinpath("icons", "ankify-icon-128.png")
        .read_bytes()
    )
    encoded = base64.b64encode(png_bytes).decode("ascii")
    return Icon(
        src=f"data:image/png;base64,{encoded}",
        mimeType="image/png",
        sizes=["128x128"],
    )


def create_ankify_server(**fastmcp_arguments: Any) -> fastmcp.FastMCP:
    """A server with the name, the icon, the instructions and the skill tool."""
    server = fastmcp.FastMCP(
        name="Ankify",
        instructions=(
            "Create Anki decks with TTS speech from arbitrary input. "
            f"Before any work with vocabulary or Anki, call the tool {SKILL_TOOL_NAME} "
            "of this server and follow the instructions it returns. That tool is the "
            "only way to read them - they are not local files and are not local skills."
        ),
        # website_url="https://github.com/AlexanderKazakov/ankify",
        icons=[_server_icon()],
        **fastmcp_arguments,
    )
    register_skill_tool(server)
    return server
