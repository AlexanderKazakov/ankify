<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="design/logo/ankify-lockup-dark.png">
    <img src="design/logo/ankify-lockup-light.png" alt="Ankify" width="330">
  </picture>
</p>

# Ankify

Turn the words and texts you meet into Anki cards with speech. You type nothing into Anki, and the new cards are on your phone a few seconds later.

Ankify is an MCP server for AI clients such as Claude Desktop and Cursor. It comes with a Chrome extension that collects what you want to learn.

## How it works

1. **Collect.** The [Chrome extension](chrome-extension/README.md) copies the phrases you saved in Google Translate. It also keeps any text you add. Paste the text in the extension popup, or select it on a web page and choose "Add to Ankify" in the right-click menu.
2. **Build the table.** You ask your AI client for cards. It calls `get_new_input_from_Chrome_extension` to get the new phrases and texts. It follows the packaged skill and shows you a vocabulary table with precise translations. You review the table.
3. **Make the deck.** The AI client calls `convert_TSV_to_Anki_deck`. The tool adds text-to-speech audio and packs everything into an Anki `.apkg` file.
4. **Import.** The AI client calls `import_deck_into_Anki_desktop`. The tool imports the deck into your Anki desktop app and syncs it to AnkiWeb. You click nothing.

The tools `get_new_input_from_Chrome_extension` and `import_deck_into_Anki_desktop` work on the local server only. The automatic import needs macOS, see [Automatic import into Anki (macOS)](#automatic-import-into-anki-macos). On other systems you open the `.apkg` file in Anki yourself.

## Features

- **No API keys needed locally**: the local server uses free Edge TTS. Azure and AWS Polly are optional.
- **Many languages**: text-to-speech with Edge TTS, Azure and AWS Polly.
- **Any MCP client**: run the server locally, or deploy it to AWS Lambda.
- **Agent Skill**: `src/ankify/resources/skills/anki-vocabulary-builder/` - a standard `SKILL.md`-format folder. The MCP server returns it through the tool `read_vocabulary_builder_skill`. The folder can also be copied directly into your agent's skills.
- **Deck files**: the local server writes the `.apkg` files to `~/Downloads/ankify`.

If the deck name is equal to the name of an existing deck in your Anki, it will be loaded directly into the existing deck. Clarification of possible note types: see [docs/Anki_note_types.md](docs/Anki_note_types.md). On the order of new cards, see [docs/Anki_new_card_order.md](docs/Anki_new_card_order.md).

## Installation

```bash
git clone https://github.com/AlexanderKazakov/ankify.git
cd ankify
uv venv --python 3.12
```

### Local MCP Server

For a local MCP server with free Edge TTS:

```bash
uv pip install -e .[local-mcp]
```

To also enable Azure and AWS Polly TTS providers (require API keys), add their extras:

```bash
uv pip install -e .[local-mcp,tts-azure,tts-aws]
```

### AWS Lambda Deployment

See [infra/README.md](infra/README.md) for deployment instructions. The AWS IAM
setup is documented in [docs/aws_iam_settings.md](docs/aws_iam_settings.md).

### Development

Install exactly the versions from `uv.lock`:

```bash
uv sync --locked --all-extras
```

Enable the pre-commit hook once per clone. It formats and lints the staged files
under `src/` with ruff:

```bash
git config core.hooksPath .githooks
```

Update `uv.lock` to newer releases. uv skips releases younger than 7 days, see
`[tool.uv]` in `pyproject.toml`:

```bash
uv lock --upgrade
```

#### Tests
Run all tests:
```bash
uv run pytest
```

Run the fast tests only (skip the TTS provider tests):
```bash
uv run pytest tests/ --ignore=tests/unit/tts/test_tts_providers.py
```

The full TTS provider test (`tests/unit/tts/test_tts_providers.py`) generates MP3
audio and asks Azure Speech-to-Text to transcribe it back. It calls the real
services and takes several minutes. A failed call is repeated after a wait, see
`tests/unit/tts/live_api_retries.py`.

On macOS the test converts MP3 to PCM with `afconvert`, a part of macOS. No extra
install is needed.

On Linux, Azure Speech SDK needs GStreamer at runtime to read compressed audio
such as MP3. Microsoft documents this compressed-audio GStreamer setup for Linux
and Windows:
https://learn.microsoft.com/azure/ai-services/speech-service/how-to-use-codec-compressed-audio-input-streams

Install GStreamer before running those tests on Linux:

```bash
# Ubuntu/Debian
sudo apt-get install -y libgstreamer1.0-0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good
```

GitHub Actions runs the tests in two workflows:

- `Tests` (`.github/workflows/test.yml`) runs format, lint and all tests except
  the TTS provider test on every push and pull request.
- `TTS provider test` (`.github/workflows/tts-provider-test.yml`) installs
  GStreamer and runs the TTS provider test. It starts when a push to `main`
  changes a file that the test depends on, once a week, and on a manual start
  on the GitHub Actions page. The list of these files is in the workflow file.

Run a single test directory, file, or test:
```bash
uv run pytest tests/path/to/test_directory -v
uv run pytest tests/path/to/test_file.py -v
uv run pytest tests/path/to/test_file.py::test_name -v
```

#### Linter
```bash
uv run ruff check src/
```

## MCP Server

### Local MCP Server (stdio)

Add to your MCP client (Claude Desktop, Cursor, etc.) configuration:

```json
{
  "mcpServers": {
    "ankify": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/ankify",
        "run",
        "python",
        "-m",
        "ankify.mcp.ankify_mcp_server"
      ]
    }
  }
}
```

### AWS Deployment (HTTP)

Deploy to AWS Lambda for hosted MCP access. See [infra/README.md](infra/README.md) for instructions.

### Tools

- `read_vocabulary_builder_skill` - returns the packaged Ankify skill. The AI client reads and follows it to build the vocabulary table. A call without arguments returns `SKILL.md`. A call with `reference_files` returns only the listed reference files, for example the file of one note type and the files of two languages.
- `convert_TSV_to_Anki_deck` - convert a TSV vocabulary table to an `.apkg` file with TTS audio. The AI client should read the skill with `read_vocabulary_builder_skill` before calling this tool.
- `import_deck_into_Anki_desktop` - local server only. Imports the `.apkg` file into the Anki desktop app and syncs it to AnkiWeb, see below.
- `get_new_input_from_Chrome_extension` - local server only. Returns what the Chrome extension collected since the last call: the phrases you saved in Google Translate as a Markdown table, and the texts you added in the extension as a list. It needs the Chrome extension below.

### Chrome extension: your own texts and Google Translate saved phrases

The [chrome-extension](chrome-extension/README.md) collects input for the AI
client in two ways and writes it to `~/Downloads/ankify`:

- You can add any text yourself: paste or type it in the extension popup, or
  select text on a web page and choose "Add to Ankify" in the right-click menu.
  The popup lists the texts you added, and you can edit or delete them there.
  They go to `text-input-<id>.json`.
- If you save words in Google Translate (the "Saved" list with the star), the
  extension copies that list to `google-translate-<id>.json` every 15 minutes.

The local MCP server reads both files through `get_new_input_from_Chrome_extension`
and returns only the items it has not returned before. Ask the AI client for cards
from your added texts or saved words, and it calls the tool first.

The server remembers the returned items in `~/ankify/processed_text_input.json`
and `~/ankify/processed_saved_phrases.json`, per extension file. Items you delete
in the extension or remove from the Saved list are forgotten, so adding them again
makes them new again. A missing extension file forgets nothing: you can delete
`~/Downloads/ankify` at any time, and a Chrome profile that has not written its
files yet does not matter. Delete the two files in `~/ankify` to start over.

The Google Translate part is unofficial. Google offers no API for the Saved list,
so the extension reads the Saved page itself and can stop working when Google
changes it.

### Automatic import into Anki (macOS)

On the local server, the AI client calls `import_deck_into_Anki_desktop` with the
file from `convert_TSV_to_Anki_deck`. That tool imports the deck into the Anki
desktop app and syncs it to AnkiWeb, so the cards are on your phone a few seconds
later. You do not open Anki and you do not click anything. Requirements:

- macOS, and Anki installed with the Anki launcher (Anki 25.06 or later from
  apps.ankiweb.net). The launcher keeps Anki's own Python environment in
  `~/Library/Application Support/AnkiProgramFiles`, and ankify uses exactly that
  environment, so the library version always matches your Anki.
- Your Anki profile is signed in to AnkiWeb with "Automatically sync on profile
  open/close" turned on (that is Anki's default). With several profiles, the one
  you opened last is used.

What happens when Anki is closed: a short script runs with Anki's own interpreter.
It writes a backup into Anki's backups folder, imports the deck with the same call
Anki's Import dialog uses, and closes the collection. Then Anki is started as a
background process without a window or Dock icon. It syncs on profile open, receives
the normal quit request, syncs again on close and exits. The tool checks the
collection afterwards and reports "Synced to AnkiWeb" only when every note was
accepted. The whole step takes about ten seconds. Anki's output goes to
`~/ankify/anki-background.log`.

What happens when Anki is open: the deck file is handed to Anki, which shows its
Import dialog. Click Import there. Anki syncs when you close it.

When Anki is not installed this way, or on another platform, the tool reports that
it is not available, the AI client gives you the link to the `.apkg` file, and you
import it by hand. The deck files are in `~/Downloads/ankify`. You can delete them
after the import.

Safety: the import and the sync are single database transactions in Anki's own
code. An error rolls them back on your Mac and on AnkiWeb. If the background Anki
does not finish within ninety seconds, for example because AnkiWeb asks a question
that needs you, it is stopped, which is as safe as an Anki crash, and the tool tells
you to open Anki once. Your cards are in the collection either way.

## TTS Providers

| Provider  | Package                            | Cost             | Notes                                                                              |
| --------- | ---------------------------------- | ---------------- | ---------------------------------------------------------------------------------- |
| Azure     | `azure-cognitiveservices-speech` | Paid (free tier) | The broadest language support. Good quality. "Neural" engines only.               |
| AWS Polly | `boto3`                          | Paid (free tier) | Good quality for "Neural" engine. Worse for languages with "Standard" engine only. |
| Edge      | `edge-tts`                       | Free             | Good quality, same to Azure. May rate-limit, but usually enough for local usage.   |

From my (limited to English, German, and Russian) experience, all "Neural" engines create good enough pronunciation in 99.9% cases and good for learning. "Standard" engines are a bit worse and OK for native speakers to understand, but not good enough to learn a foreign language pronunciation. But "Standard" engines are only on AWS, so it's quite unlikely you'll use them anyway, while all the default options use providers with "Neural" engines.

Install specific providers:

```bash
uv pip install -e .[tts-azure]
uv pip install -e .[tts-aws]
uv pip install -e .[tts-edge]
```

## Environment Variables

Provider credentials can be set via environment variables or `.env` file, see `.env.example`.

## License

MIT
