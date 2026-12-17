# The image of the public server.
#
#   docker build --file deployment/Dockerfile --tag ankify-public-server .
#
# The digests were compared on 2026-12-17 with github.com/docker-library/repo-info and,
# for uv, with `gh attestation verify`.

FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
# The dependencies first: Docker uses this layer again when only the code changes.
RUN uv sync --locked --extra public-server --no-install-project
COPY src ./src
RUN uv sync --locked --extra public-server --no-editable

FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
# GitHub connects the image with the repository through this label.
LABEL org.opencontainers.image.source=https://github.com/AlexanderKazakov/ankify
RUN useradd --system --uid 10001 --create-home ankify \
    && install --directory --owner=ankify --group=ankify /var/lib/ankify/decks
COPY --from=builder /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER ankify
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["python", "-m", "ankify.mcp.ankify_public_server"]
