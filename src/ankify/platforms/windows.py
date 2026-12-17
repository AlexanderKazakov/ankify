import os
from pathlib import Path
from uuid import UUID

from ..logging import get_logger
from .base import Platform

logger = get_logger(__name__)

# Ids of the Windows "known folders". The user can move each of them.
DOWNLOADS = UUID("374DE290-123F-4565-9164-39C4925E467B")
ROAMING_APP_DATA = UUID("3EB685DB-65F9-4CF6-A03A-E3EF65729F3D")
LOCAL_APP_DATA = UUID("F1B32785-6FBA-4FCF-9D55-7B8E7F157091")


class Windows(Platform):
    def downloads_folder(self) -> Path | None:
        return known_folder(DOWNLOADS)

    def anki_data_folders(self) -> list[Path]:
        app_data = known_folder(ROAMING_APP_DATA) or Path.home() / "AppData/Roaming"
        return [app_data / "Anki2"]

    def chrome_data_folders(self) -> list[Path]:
        app_data = known_folder(LOCAL_APP_DATA) or Path.home() / "AppData/Local"
        return [
            app_data / "Google/Chrome/User Data",
            app_data / "Chromium/User Data",
        ]

    def open_deck_in_anki(self, deck_file: Path) -> bool:
        try:
            os.startfile(deck_file)
        except OSError as error:
            logger.info("Cannot open %s: %s", deck_file, error)
            return False
        return True

    def environment_python(self, environment_folder: Path) -> Path:
        return environment_folder / "Scripts" / "python.exe"


def known_folder(folder_id: UUID) -> Path | None:
    """Asks Windows for a known folder. None when Windows does not know it."""
    import ctypes

    identifier = (ctypes.c_ubyte * 16).from_buffer_copy(folder_id.bytes_le)
    path = ctypes.c_wchar_p()
    try:
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(identifier), 0, None, ctypes.byref(path)
        )
        if result != 0 or not path.value:
            logger.info("Windows does not know the folder %s: %s", folder_id, result)
            return None
        return Path(path.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path)
