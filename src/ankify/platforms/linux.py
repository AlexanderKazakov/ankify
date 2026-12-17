import subprocess
from pathlib import Path

from ..logging import get_logger
from .base import Platform, start_program

logger = get_logger(__name__)


class Linux(Platform):
    def downloads_folder(self) -> Path | None:
        # The folder has a translated name on many systems, for example ~/Загрузки.
        try:
            completed = subprocess.run(
                ["xdg-user-dir", "DOWNLOAD"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                timeout=5,
            )
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            logger.info("xdg-user-dir does not work: %s", error)
            return None
        folder = Path(completed.stdout.strip())
        # Without a configured Downloads folder the command prints the home folder.
        if not folder.is_absolute() or folder == Path.home():
            return None
        return folder

    def anki_data_folders(self) -> list[Path]:
        home = Path.home()
        return [
            # The official packages, the launcher, pip, and most distribution packages.
            home / ".local/share/Anki2",
            # Flatpak from Flathub.
            home / ".var/app/net.ankiweb.Anki/data/Anki2",
        ]

    def chrome_data_folders(self) -> list[Path]:
        home = Path.home()
        return [
            home / ".config/google-chrome",
            home / ".config/chromium",
            home / "snap/chromium/common/chromium",
            home / ".var/app/com.google.Chrome/config/google-chrome",
        ]

    def open_deck_in_anki(self, deck_file: Path) -> bool:
        # A second Anki passes the file to the running one and exits. `xdg-open` is
        # for installations without the `anki` command, such as Flatpak. It comes
        # second, because without a file association it opens an archive manager.
        return start_program(["anki", str(deck_file)]) or start_program(
            ["xdg-open", str(deck_file)]
        )
