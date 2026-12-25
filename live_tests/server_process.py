"""Runs the public server as a process of its own on this computer."""

import os
import signal
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values, find_dotenv

from ankify.mcp.ankify_public_server import SECONDS_TO_FINISH_OPEN_REQUESTS

from .live_server import PROJECT_DIRECTORY, HiddenValues, LiveServer

SECONDS_TO_START = 30


class ServerProcess(LiveServer):
    """`settings` are the ANKIFY__ settings of the server, without `ANKIFY__`."""

    def __init__(
        self,
        *,
        port: int,
        stand_in_google_url: str,
        log_file: Path,
        settings: dict[str, str],
    ) -> None:
        self.url = server_process_url(port)
        self.stand_in_google_url = stand_in_google_url
        self.log_file = log_file
        self._settings = HiddenValues(
            {
                "PUBLIC_SERVER__URL": self.url,
                "PUBLIC_SERVER__LISTEN_PORT": str(port),
                **settings,
            }
        )
        self._process: subprocess.Popen | None = None

    def start(self) -> None:
        with self.log_file.open("ab") as log:
            self._process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "live_tests.server_with_stand_in_google",
                    "--stand-in-google",
                    self.stand_in_google_url,
                ],
                cwd=PROJECT_DIRECTORY,
                env=_environment(self._settings),
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        try:
            self.wait_until_it_answers(SECONDS_TO_START, self._ended_at_start)
        except RuntimeError as e:
            self.stop()
            raise RuntimeError(
                f"The live server did not start: {e}\nIts log:\n{self.log_text()[-3000:]}"
            ) from None

    def _ended_at_start(self) -> str | None:
        assert self._process is not None
        return None if self._process.poll() is None else "The process ended"

    def stop(self) -> None:
        if self._process is None or self._process.poll() is not None:
            return
        self._process.send_signal(signal.SIGTERM)
        try:
            self._process.wait(timeout=SECONDS_TO_FINISH_OPEN_REQUESTS + 10)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
            raise RuntimeError("The live server did not stop after SIGTERM") from None

    def restart(self) -> None:
        self.stop()
        self.start()

    def log_text(self) -> str:
        return self.log_file.read_text(encoding="utf-8", errors="replace")


def server_process_url(port: int) -> str:
    return f"http://localhost:{port}"


def _environment(settings: dict[str, str]) -> HiddenValues:
    """The environment of the server process: only the given ANKIFY__ settings."""
    environment = HiddenValues(
        (name, value)
        for name, value in os.environ.items()
        if not name.startswith("ANKIFY__")
    )
    # The server reads the file .env at start. A setting with an empty value here wins
    # over the file, and the server takes an empty value as a missing one.
    for name in dotenv_values(find_dotenv()):
        if name.startswith("ANKIFY__"):
            environment[name] = ""
    environment.update({f"ANKIFY__{name}": value for name, value in settings.items()})
    # The log output of FastMCP breaks a line after this number of characters. With the
    # default of 80, a log message is spread over several lines of the log file.
    environment["COLUMNS"] = "200"
    return environment
