"""The addresses where the Chrome extension uploads and deletes its input."""

import json
from uuid import UUID

import fastmcp
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from ..chrome_extension.server_input import INPUT_KINDS, ExtensionInput
from ..logging import get_logger
from .sign_in import app_user_id_of_request

MAX_UPLOAD_BYTES = 2_000_000

logger = get_logger("ankify.mcp.extension_upload")


def register_extension_upload(
    server: fastmcp.FastMCP, extension_input: ExtensionInput
) -> None:
    @server.custom_route("/extension-input/{install_id:uuid}/{kind}", methods=["PUT"])
    async def upload(request: Request) -> Response:
        app_user_id = app_user_id_of_request(request)
        if app_user_id is None:
            return _not_signed_in()
        kind = request.path_params["kind"]
        if kind not in INPUT_KINDS:
            return PlainTextResponse("Unknown kind of input", status_code=404)
        body = await _read_body(request)
        if body is None:
            return PlainTextResponse(
                f"The limit is {MAX_UPLOAD_BYTES} bytes", status_code=413
            )
        install_id: UUID = request.path_params["install_id"]
        try:
            await extension_input.save(app_user_id, install_id, kind, json.loads(body))
        except ValueError as e:
            logger.warning("Refused an upload of the Chrome extension: %s", e)
            return PlainTextResponse(str(e), status_code=400)
        return Response(status_code=204)

    @server.custom_route("/extension-input/{install_id:uuid}", methods=["DELETE"])
    async def delete(request: Request) -> Response:
        app_user_id = app_user_id_of_request(request)
        if app_user_id is None:
            return _not_signed_in()
        await extension_input.delete(app_user_id, request.path_params["install_id"])
        return Response(status_code=204)


async def _read_body(request: Request) -> bytes | None:
    """None when the body is too large. Reads not more than needed to know that."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            return None
    return bytes(body)


def _not_signed_in() -> Response:
    return PlainTextResponse(
        "Sign in first", status_code=401, headers={"WWW-Authenticate": "Bearer"}
    )
