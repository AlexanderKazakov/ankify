"""Runs a script with Anki's own library, in the version of the installed Anki.

The library is the package `anki` from PyPI, the code the Anki app itself is built on.
It comes without the user interface. The version must match the installed Anki,
because a newer library may change the collection file in a way an older Anki cannot
read. Most Anki packages contain no Python interpreter that could run a script, so
the library gets its own small environment in `~/ankify/anki-library/<version>`.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import uv

from ..logging import get_logger
from ..platforms import current_platform
from ..platforms.base import child_environment
from .errors import AnkiDesktopError

logger = get_logger(__name__)

LIBRARY_FOLDER = Path("~/ankify/anki-library").expanduser()
SCRIPT = Path(__file__).parent / "runs_with_anki_library" / "import_and_sync.py"

INSTALL_TIMEOUT_S = 300.0
SCRIPT_TIMEOUT_S = 420.0

# Written after a complete installation. It also marks the folders ankify may delete.
_COMPLETE_MARKER = ".ankify-complete"

# The same protection as in pyproject.toml: no package releases younger than 7 days.
# The Anki library is exempt. Its version is fixed by the installed Anki.
_PACKAGE_AGE_OPTIONS = [
    "--exclude-newer",
    "7 days",
    "--exclude-newer-package",
    "anki=0 days",
]


def run_import_script(python: Path, arguments: list[str]) -> str:
    """Runs `import_and_sync.py` and returns its output.

    Raises AnkiDesktopError when the script printed nothing at all.
    """
    # -E and -s: ignore Python settings and packages from outside the environment.
    command = [str(python), "-E", "-s", "-B", "-X", "utf8", str(SCRIPT), *arguments]
    try:
        completed = _run(command, timeout_s=SCRIPT_TIMEOUT_S)
    except subprocess.TimeoutExpired as error:
        logger.error("The import script did not finish in %s s", SCRIPT_TIMEOUT_S)
        if error.stdout:
            output = error.stdout
            # Python does not decode the output on every system when the timeout hits.
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            return output
        raise AnkiDesktopError(
            f"the import did not finish within {SCRIPT_TIMEOUT_S:.0f} seconds"
        ) from error
    if completed.returncode != 0 or not completed.stdout.strip():
        logger.error("The import script failed: %s", completed.stderr.strip())
    if not completed.stdout.strip():
        raise AnkiDesktopError(f"the import script failed: {_last_line(completed)}")
    return completed.stdout


def library_python(anki_version: str) -> Path:
    """Returns an interpreter that can import the Anki library of this version.

    Installs the library on the first use, and again after an update of Anki. That
    needs an internet connection.
    """
    folder = LIBRARY_FOLDER / anki_version
    python = current_platform().environment_python(folder)
    if _is_complete(folder, python):
        return python

    logger.info("Installing the Anki library %s into %s", anki_version, folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    _run_uv(["venv", "--clear", "--no-project", "--python", sys.executable, folder])
    _run_uv(
        [
            "pip",
            "install",
            "--python",
            python,
            "--only-binary",
            ":all:",
            *_PACKAGE_AGE_OPTIONS,
            f"anki=={anki_version}",
        ]
    )
    (folder / _COMPLETE_MARKER).touch()
    _delete_other_versions(folder)
    return python


def _is_complete(folder: Path, python: Path) -> bool:
    if not (folder / _COMPLETE_MARKER).is_file() or not python.exists():
        return False
    # The environment uses the interpreter it was created from. That one may be gone.
    for line in (folder / "pyvenv.cfg").read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "home":
            return Path(value.strip()).is_dir()
    return False


def _delete_other_versions(current_folder: Path) -> None:
    for folder in current_folder.parent.iterdir():
        if folder != current_folder and (folder / _COMPLETE_MARKER).is_file():
            logger.info("Deleting the unused Anki library in %s", folder)
            shutil.rmtree(folder, ignore_errors=True)


def _run_uv(arguments: list[str | Path]) -> None:
    command = [uv.find_uv_bin(), "--no-config", *(str(item) for item in arguments)]
    try:
        completed = _run(command, timeout_s=INSTALL_TIMEOUT_S)
    except subprocess.TimeoutExpired as error:
        raise AnkiDesktopError(
            "the download of the Anki library took too long. Check the internet "
            "connection and try again"
        ) from error
    if completed.returncode != 0:
        logger.error("uv failed: %s", completed.stderr.strip())
        raise AnkiDesktopError(
            f"cannot install the Anki library: {_last_line(completed)}"
        )


def _run(command: list[str], *, timeout_s: float) -> subprocess.CompletedProcess[str]:
    # The MCP protocol uses stdin and stdout of this server, so no child may get them.
    return subprocess.run(
        command,
        env=child_environment(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        # Without this flag a console window appears on Windows.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _last_line(completed: subprocess.CompletedProcess[str]) -> str:
    lines = [line.strip() for line in completed.stderr.splitlines() if line.strip()]
    return lines[-1] if lines else f"exit code {completed.returncode}, no output"
