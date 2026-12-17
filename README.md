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
4. **Import.** The AI client calls `import_deck_into_Anki_desktop`. The tool imports the deck into your Anki desktop app and syncs it to AnkiWeb. If Anki is closed, you click nothing. If it is open, you click Import once, see [Automatic import into Anki](#automatic-import-into-anki).

## Features

- **No API keys needed**: the server uses free Edge TTS. Azure and AWS Polly are optional.
- **Many languages**: text-to-speech with Edge TTS, Azure and AWS Polly.
- **Local MCP server**: it runs on your computer and works with every MCP client that can start a local server, for example Claude Desktop and Cursor.
- **Agent Skill**: `src/ankify/resources/skills/anki-vocabulary-builder/` - a standard `SKILL.md`-format folder. The MCP server returns it through the tool `read_vocabulary_builder_skill`. The folder can also be copied directly into your agent's skills.
- **Deck files**: the server writes the `.apkg` files to the folder `ankify` in your Downloads folder.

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

The tests of the public server need Postgres. Without it they are skipped:
```bash
docker compose -f deployment/development/compose.yaml up -d --wait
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

### Public MCP Server (HTTP)

The public server is in development. It speaks MCP over HTTP, so that AI clients on the web can reach it. App users sign in with a Google account. Only the accounts from the settings may sign in.

It offers the same tools as the local server, except `import_deck_into_Anki_desktop`. The Chrome extension can send its input to the public server, see [chrome-extension/README.md](chrome-extension/README.md). The convert tool returns a link to the deck file. The link works for 24 hours.

The public server has limits, because every deck costs TTS money: 100 characters per note side, 100 notes per deck, 500 notes per app user per day, and 1,000,000 TTS characters per day for all app users together. The settings can change them. The local server has no limits.

Install it and set the variables for the public server from `.env.example` in your `.env` file:

```bash
uv sync --locked --extra public-server
```

Start its database, Postgres in a container:

```bash
docker compose -f deployment/development/compose.yaml up -d --wait
```

Start it:

```bash
uv run python -m ankify.mcp.ankify_public_server
```

The MCP address is then `http://localhost:8000/mcp`.

[deployment/README.md](deployment/README.md) describes how the public server runs on a Hetzner machine.

### Tools

- `read_vocabulary_builder_skill` - returns the packaged Ankify skill. The AI client reads and follows it to build the vocabulary table. A call without arguments returns `SKILL.md`. A call with `reference_files` returns only the listed reference files, for example the file of one note type and the files of two languages.
- `convert_TSV_to_Anki_deck` - convert a TSV vocabulary table to an `.apkg` file with TTS audio. The AI client should read the skill with `read_vocabulary_builder_skill` before calling this tool. When Edge TTS gives no audio for some texts, the deck still has all the cards, and the result lists the silent texts.
- `import_deck_into_Anki_desktop` - imports the `.apkg` file into the Anki desktop app and syncs it to AnkiWeb, see below.
- `get_new_input_from_Chrome_extension` - returns what the Chrome extension collected since the last call: the phrases you saved in Google Translate as a Markdown table, and the texts you added in the extension as a list. It needs the Chrome extension below.

### Chrome extension: your own texts and Google Translate saved phrases

The [chrome-extension](chrome-extension/README.md) collects input for the AI
client in two ways and writes it to the folder `ankify` in your Downloads folder:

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

### Automatic import into Anki

The AI client calls `import_deck_into_Anki_desktop` with the file from
`convert_TSV_to_Anki_deck`. The tool backs up your collection, imports the deck and
syncs it to AnkiWeb, so the cards are on your phone a few seconds later.

**If Anki is closed**, you click nothing.

**If Anki is open**, you click once. Anki keeps all your cards in one file and locks it
while it is open, so that no other program can damage it. Ankify cannot import the deck
itself then. It passes the deck to Anki, Anki shows its Import dialog, and you click
Import. The new cards sync when you close Anki or click Sync.

Requirements:

- Anki 23.12 or later, opened at least once.
- To sync, sign in to AnkiWeb in Anki and keep its automatic sync on. With several
  profiles, the one you opened last is used.

## TTS Providers

| Provider  | Package                            | Cost             | Notes                                                                              |
| --------- | ---------------------------------- | ---------------- | ---------------------------------------------------------------------------------- |
| Azure     | `httpx`                          | Paid (free tier) | The broadest language support. Good quality. "Neural" engines only.               |
| AWS Polly | `boto3`                          | Paid (free tier) | Good quality for "Neural" engine. Worse for languages with "Standard" engine only. |
| Edge      | `edge-tts`                       | Free             | Good quality, same to Azure. Unofficial, sometimes drops requests. Ankify repeats them. Texts that still fail stay silent. |

From my (limited to English, German, and Russian) experience, all "Neural" engines create good enough pronunciation in 99.9% cases and good for learning. "Standard" engines are a bit worse and OK for native speakers to understand, but not good enough to learn a foreign language pronunciation. But "Standard" engines are only on AWS, so it's quite unlikely you'll use them anyway, while all the default options use providers with "Neural" engines.

Install specific providers:

```bash
uv pip install -e .[tts-azure]
uv pip install -e .[tts-aws]
uv pip install -e .[tts-edge]
```

## Environment Variables

Provider credentials can be set via environment variables or `.env` file, see `.env.example`.

The AWS user for AWS Polly needs one IAM permission, see [docs/aws_iam_settings.md](docs/aws_iam_settings.md).

## License

MIT
