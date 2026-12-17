"""Imports a finished deck into the Anki desktop app and syncs it to AnkiWeb.

Works the same on every operating system and with every way to install Anki. The
differences are in `ankify.platforms`. With Anki closed, the app user clicks nothing:

1. `profile.py` finds the Anki profile and the version of the installed Anki.
2. `library.py` gets Anki's own library in that version from PyPI.
3. `runs_with_anki_library/import_and_sync.py` runs with that library: backup,
   sync, import, sync.

While Anki is open, only Anki itself can change the collection. Then the deck file is
handed to Anki, which shows its Import dialog, and the app user clicks Import.
"""

from .delivery import DeliveryResult, deliver_deck
from .errors import AnkiDesktopError
from .profile import AnkiProfile, find_profile

__all__ = [
    "AnkiDesktopError",
    "AnkiProfile",
    "DeliveryResult",
    "deliver_deck",
    "find_profile",
]
