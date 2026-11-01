"""Where the Ankify Chrome extension writes its files.

The extension can only write below the Chrome download directory. It writes
`google-translate-<install id>.json` (see `google_translate_saved.py`) and
`text-input-<install id>.json` (see `text_input.py`) into this folder. The path is
hardcoded on purpose. Everything in the folder can be deleted at any time.
"""

from pathlib import Path

EXTENSION_FILES_DIRECTORY = Path("~/Downloads/ankify").expanduser()
