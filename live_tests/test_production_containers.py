"""What only the production containers have: Caddy in front of the server, and the
start command and the health check of the image.

These journeys run only with `--production-containers`.
"""

import httpx


async def test_address_without_https_leads_to_https(production_containers):
    """An app user who types the address without https:// still arrives."""
    async with httpx.AsyncClient() as http:
        response = await http.get(f"{production_containers.http_url}/health")

    assert response.status_code == 308
    # Caddy names its HTTPS port 443. The containers of the tests publish another one.
    assert response.headers["Location"] == "https://mcp.localhost/health"


def test_image_starts_with_its_own_command_and_passes_its_health_check(
    production_containers,
):
    """The other journeys start the server code of the image with the stand-in
    Google. Here the container starts as on the Hetzner machine, and the deployment
    script waits for the same health check."""
    production_containers.start_server_with_own_command()
