"""The containers of deployment/production on this computer.

`ProductionContainers.start()` builds the image from the code in this folder. Then it
starts Caddy, the public server and Postgres with deployment/production/compose.yaml.
The file live_tests/compose.yaml changes only what a test run needs: free ports that
only this computer reaches, and the stand-in Google.

The address is https://mcp.localhost:<port>. Caddy signs the certificate for it with
its own certificate authority. The HTTP clients of the tests check the certificate
against this authority. The browser of the tests has no setting for one more authority,
so it accepts every certificate.

Every run starts with new, empty volumes and removes everything at its end.
"""

import os
import shutil
import socket
import ssl
import subprocess
import time
from pathlib import Path

from ankify.settings import AzureProviderAccess

from .live_server import PROJECT_DIRECTORY, HiddenValues, LiveServer

# The name of the containers, networks and volumes of the tests starts with this. The
# real containers on the Hetzner machine have the project name `ankify`.
PROJECT = "ankify-live-tests"
IMAGE = "ankify-live-tests"
DOMAIN = "localhost"
PUBLIC_HOST = f"mcp.{DOMAIN}"

SERVER = "ankify"
SERVER_WITH_OWN_COMMAND = "ankify-with-own-command"
_SERVICES = ("caddy", SERVER, "postgres", "stand-in-google", SERVER_WITH_OWN_COMMAND)
_OWN_COMMAND_PROFILE = "own-command"
_COMPOSE_FILES = (
    PROJECT_DIRECTORY / "deployment" / "production" / "compose.yaml",
    PROJECT_DIRECTORY / "live_tests" / "compose.yaml",
)
_CERTIFICATE_AUTHORITY_OF_CADDY = "/data/caddy/pki/authorities/local/root.crt"

# The first build downloads the base image and all packages.
SECONDS_TO_BUILD_THE_IMAGE = 900
SECONDS_TO_START = 120
# Longer than stop_grace_period of the public server in the production compose file.
SECONDS_TO_STOP = 100
# Docker gives this exit code to a container that it had to kill.
_KILLED = 137
# Docker changes a network interface of this computer for every container that starts
# or ends. Chromium sees that as a new network. Then it closes its HTTP/2 connections,
# and a request that is open at this moment fails with ERR_NETWORK_CHANGED. On Linux
# the last change comes up to 2 seconds after the start of a container. So the browser
# of the tests may be used again this long after a change of the containers.
_SECONDS_UNTIL_THE_BROWSER_KNOWS_THE_NETWORK = 3
_COMMANDS_THAT_CHANGE_CONTAINERS = ("up", "stop", "rm", "down")


class ProductionContainers(LiveServer):
    """`settings` are the ANKIFY__ settings of the server, without `ANKIFY__`. The
    server gets only the ones that a compose file lists."""

    def __init__(
        self,
        *,
        https_port: int,
        http_port: int,
        stand_in_google_port: int,
        results_directory: Path,
        settings: dict[str, str],
    ) -> None:
        self.url = production_containers_url(https_port)
        # Caddy sends requests at this address to HTTPS.
        self.http_url = f"http://{PUBLIC_HOST}:{http_port}"
        self.stand_in_google_url = f"http://127.0.0.1:{stand_in_google_port}"
        self._results_directory = results_directory
        # Compose would read a file `.env`. This empty file takes its place.
        self._no_settings_file = results_directory / "no-settings.env"
        self._environment = HiddenValues(
            (name, value)
            for name, value in os.environ.items()
            if not name.startswith("ANKIFY__")
        )
        self._environment.update(
            {
                "ANKIFY__DEPLOYMENT__DOMAIN": DOMAIN,
                "ANKIFY__DEPLOYMENT__IMAGE": IMAGE,
                "ANKIFY__DEPLOYMENT__POSTGRES_PASSWORD": "live-tests",
                # The production compose file wants a region.
                "ANKIFY__PROVIDERS__AZURE__REGION": AzureProviderAccess.model_fields[
                    "region"
                ].default,
                "ANKIFY__LIVE_TESTS__HTTPS_PORT": str(https_port),
                "ANKIFY__LIVE_TESTS__HTTP_PORT": str(http_port),
                "ANKIFY__LIVE_TESTS__STAND_IN_GOOGLE_PORT": str(stand_in_google_port),
                "ANKIFY__LIVE_TESTS__DIRECTORY": str(PROJECT_DIRECTORY / "live_tests"),
                **{f"ANKIFY__{name}": value for name, value in settings.items()},
            }
        )
        self._server_container: str | None = None
        # A restart removes the container of the server and its log with it.
        self._log_of_removed_servers = ""
        self._containers_changed_at = time.monotonic()

    def start(self) -> None:
        _require_docker()
        _require_public_host()
        self._no_settings_file.write_text("", encoding="utf-8")
        self._build_image()
        # A run that was stopped can leave containers.
        self._remove_everything()
        try:
            self._compose("up", "--detach")
            self._server_container = self._container_of(SERVER)
            self.trusted_certificates = self._certificate_authority_of_caddy()
            self.wait_until_it_answers(SECONDS_TO_START, self._server_has_ended)
            self._wait_until_the_browser_knows_the_network()
        except Exception:
            self._keep_logs()
            self._remove_everything()
            raise

    def stop(self) -> None:
        try:
            self._stop_server()
        finally:
            self._keep_logs()
            self._remove_everything()

    def restart(self) -> None:
        """A deployment removes the container of the server and creates a new one. The
        volumes with the decks and the database stay."""
        self._stop_server()
        assert self._server_container is not None
        self._log_of_removed_servers += _log_of(self._server_container)
        self._compose("up", "--detach", "--force-recreate", "--no-deps", SERVER)
        self._server_container = self._container_of(SERVER)
        self.wait_until_it_answers(SECONDS_TO_START, self._server_has_ended)
        self._wait_until_the_browser_knows_the_network()

    def log_text(self) -> str:
        if self._server_container is None:
            return self._log_of_removed_servers
        return self._log_of_removed_servers + _log_of(self._server_container)

    def log_text_of_all_programs(self) -> str:
        return self.log_text() + _log_of(self._container_of("caddy"))

    def start_server_with_own_command(self) -> None:
        """Starts one more container of the public server, without the changes for the
        tests, and waits until the health check of the image passes. The deployment
        script waits for the same. Raises with the log of the container otherwise."""
        try:
            self._compose(
                "up",
                "--detach",
                "--no-deps",
                "--wait",
                "--wait-timeout",
                "90",
                SERVER_WITH_OWN_COMMAND,
                with_own_command=True,
            )
        except RuntimeError as e:
            self._keep_logs()
            log_file = self._results_directory / f"{SERVER_WITH_OWN_COMMAND}.log"
            raise RuntimeError(f"{e}\nThe log of the container is {log_file}") from None
        finally:
            self._compose(
                "rm",
                "--stop",
                "--force",
                SERVER_WITH_OWN_COMMAND,
                with_own_command=True,
            )
            self._wait_until_the_browser_knows_the_network()

    # Docker

    def _compose(
        self, *arguments: str, with_own_command: bool = False
    ) -> subprocess.CompletedProcess[str]:
        command = ["docker", "compose", "--project-name", PROJECT]
        command += ["--env-file", str(self._no_settings_file)]
        for file in _COMPOSE_FILES:
            command += ["--file", str(file)]
        if with_own_command:
            command += ["--profile", _OWN_COMMAND_PROFILE]
        try:
            return _run([*command, *arguments], self._environment)
        finally:
            if arguments[0] in _COMMANDS_THAT_CHANGE_CONTAINERS:
                self._containers_changed_at = time.monotonic()

    def _wait_until_the_browser_knows_the_network(self) -> None:
        ready_at = self._containers_changed_at + (
            _SECONDS_UNTIL_THE_BROWSER_KNOWS_THE_NETWORK
        )
        time.sleep(max(0.0, ready_at - time.monotonic()))

    def _build_image(self) -> None:
        image_before = _image_id(IMAGE)
        log_file = self._results_directory / "image-build.log"
        with log_file.open("wb") as log:
            result = subprocess.run(
                ["docker", "build", "--file", "deployment/Dockerfile"]
                + ["--tag", IMAGE, "."],
                cwd=PROJECT_DIRECTORY,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=SECONDS_TO_BUILD_THE_IMAGE,
            )
        if result.returncode != 0:
            log_end = log_file.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(f"The image did not build:\n{log_end}")
        if image_before and image_before != _image_id(IMAGE):
            # Every change of the code makes a new image of about 280 MB. The image
            # of the run before is removed, when no other name uses it.
            names = _docker_output(
                "image", "inspect", "--format", "{{len .RepoTags}}", image_before
            )
            if names == "0":
                subprocess.run(
                    ["docker", "image", "rm", image_before], capture_output=True
                )

    def _container_of(self, service: str) -> str:
        container = self._compose(
            "ps", "--all", "--quiet", service, with_own_command=True
        ).stdout.strip()
        if not container:
            raise RuntimeError(f"The container of `{service}` does not exist")
        return container

    def _certificate_authority_of_caddy(self) -> ssl.SSLContext:
        """Caddy creates its certificate authority at its first start."""
        end = time.monotonic() + 30
        while True:
            try:
                certificate = self._compose(
                    "exec", "--no-TTY", "caddy", "cat", _CERTIFICATE_AUTHORITY_OF_CADDY
                ).stdout
                return ssl.create_default_context(cadata=certificate)
            except (RuntimeError, ssl.SSLError) as e:
                if time.monotonic() > end:
                    raise RuntimeError(
                        f"Caddy has no certificate authority after 30 seconds: {e}"
                    ) from None
                time.sleep(0.3)

    def _server_has_ended(self) -> str | None:
        assert self._server_container is not None
        status = _docker_output(
            "inspect", "--format", "{{.State.Status}}", self._server_container
        )
        if status in ("running", "created"):
            return None
        log = _log_of(self._server_container)[-3000:]
        return f"The container of the public server is `{status}`. Its log:\n{log}"

    def _stop_server(self) -> None:
        if self._server_container is None:
            return
        self._compose("stop", SERVER)
        exit_code = _docker_output(
            "inspect", "--format", "{{.State.ExitCode}}", self._server_container
        )
        if exit_code == str(_KILLED):
            raise RuntimeError(
                "The public server did not stop after SIGTERM. Docker killed it."
            )

    def _keep_logs(self) -> None:
        """Writes the log of every container into the results directory. The log of
        the public server is `server.log`, as for the server process."""
        for service in _SERVICES:
            try:
                log = _log_of(self._container_of(service))
            except RuntimeError:
                continue
            if service == SERVER:
                log = self._log_of_removed_servers + log
            name = "server" if service == SERVER else service
            (self._results_directory / f"{name}.log").write_text(log, encoding="utf-8")

    def _remove_everything(self) -> None:
        """Removes the containers, the networks and the volumes of the tests."""
        self._compose("down", "--volumes", "--remove-orphans", with_own_command=True)
        self._server_container = None


def production_containers_url(https_port: int) -> str:
    return f"https://{PUBLIC_HOST}:{https_port}"


def _run(
    command: list[str], environment: HiddenValues | None = None
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=PROJECT_DIRECTORY,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SECONDS_TO_START + SECONDS_TO_STOP,
    )
    if result.returncode != 0:
        # The words of the command, without the files and the project name.
        short = " ".join(word for word in command if not word.startswith("/"))
        raise RuntimeError(
            f"`{short}` failed:\n{(result.stdout + result.stderr)[-3000:]}"
        )
    return result


def _docker_output(*arguments: str) -> str:
    return _run(["docker", *arguments]).stdout.strip()


def _image_id(image: str) -> str | None:
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def _log_of(container: str) -> str:
    """What the container wrote, in the order of the writing."""
    result = subprocess.run(
        ["docker", "logs", container],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def _require_docker() -> None:
    if shutil.which("docker") is None:
        raise RuntimeError(
            "The production containers need Docker. It is not installed."
        )
    try:
        _docker_output("info", "--format", "{{.ServerVersion}}")
    except RuntimeError as e:
        raise RuntimeError(f"Docker does not answer. Is it running? {e}") from None


def _require_public_host() -> None:
    try:
        socket.getaddrinfo(PUBLIC_HOST, None)
    except OSError:
        raise RuntimeError(
            f"This computer does not know the name {PUBLIC_HOST}. Add the line "
            f"`127.0.0.1 {PUBLIC_HOST}` to its hosts file."
        ) from None
