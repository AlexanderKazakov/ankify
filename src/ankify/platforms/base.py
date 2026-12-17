"""What ankify needs to know about an operating system."""

import os
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path

from ..logging import get_logger

logger = get_logger(__name__)

START_TIMEOUT_S = 10.0

# Settings of this server's own Python environment, and its credentials. Programs
# started by ankify must not see them.
_PRIVATE_VARIABLE_PREFIXES = ("ANKIFY__", "PYTHON")
_PRIVATE_VARIABLES = {
    "VIRTUAL_ENV",
    "UV_PROJECT",
    "UV_PROJECT_ENVIRONMENT",
    "UV_PYTHON",
    "UV_WORKING_DIRECTORY",
}


class Platform(ABC):
    @abstractmethod
    def downloads_folder(self) -> Path | None:
        """The Downloads folder as the system reports it. None when it is unknown."""

    @abstractmethod
    def anki_data_folders(self) -> list[Path]:
        """Where Anki may keep its profiles. One folder per way to install Anki."""

    @abstractmethod
    def chrome_data_folders(self) -> list[Path]:
        """Where Chrome may keep its profiles."""

    @abstractmethod
    def open_deck_in_anki(self, deck_file: Path) -> bool:
        """Hands the deck file to the running Anki. False when that failed."""

    def environment_python(self, environment_folder: Path) -> Path:
        """The interpreter of a Python virtual environment."""
        return environment_folder / "bin" / "python"


def child_environment() -> dict[str, str]:
    """The environment variables for programs started by ankify."""
    return {
        name: value
        for name, value in os.environ.items()
        if name not in _PRIVATE_VARIABLES
        and not name.startswith(_PRIVATE_VARIABLE_PREFIXES)
    }


def start_program(command: list[str]) -> bool:
    """Starts a program that hands a file to another program and then exits.

    True when it exited without an error, or still runs after the timeout. It is never
    stopped, because it may have become the app the user works with.
    """
    try:
        process = subprocess.Popen(
            command,
            env=child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        logger.info("Cannot start %s: %s", command[0], error)
        return False
    try:
        exit_code = process.wait(timeout=START_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return True
    if exit_code != 0:
        logger.info("%s exited with code %s", command[0], exit_code)
    return exit_code == 0
