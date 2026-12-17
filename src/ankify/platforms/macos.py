from pathlib import Path

from .base import Platform, start_program


class MacOS(Platform):
    def downloads_folder(self) -> Path | None:
        # Finder may show a translated name, but the folder on disk is always this one.
        return Path.home() / "Downloads"

    def anki_data_folders(self) -> list[Path]:
        return [Path.home() / "Library/Application Support/Anki2"]

    def chrome_data_folders(self) -> list[Path]:
        application_support = Path.home() / "Library/Application Support"
        return [
            application_support / "Google/Chrome",
            application_support / "Chromium",
        ]

    def open_deck_in_anki(self, deck_file: Path) -> bool:
        return start_program(["open", str(deck_file)])
