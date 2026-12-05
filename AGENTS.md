# Ankify - AI Coding Agent Guide


## Project Overview

Ankify converts vocabulary tables into Anki decks with text-to-speech audio. It runs as an MCP server (local stdio and HTTP on AWS) that exposes the deck-building tool and a tool that returns the vocabulary-builder skill. The AI client builds the vocabulary table by following the skill, then calls the tool. The local server also exposes a tool that returns the input collected by the Chrome extension: the phrases the app user saved in Google Translate, and the texts the app user added in the extension.

**Data flow:** Vocabulary Table (TSV, built by the AI client following the skill) → TTS → Audio Files → Anki Deck (.apkg) → `import_deck_into_Anki_desktop` tool (local server, macOS): import into the Anki desktop app → sync to AnkiWeb

**Chrome extension input flow:** Google Translate: the extension reads translate.google.com/saved → `~/Downloads/ankify/google-translate-<id>.json`. Own texts: the app user adds text in the extension popup or through its right-click menu → `~/Downloads/ankify/text-input-<id>.json`. Both → `get_new_input_from_Chrome_extension` tool (local server only) → Markdown table and numbered list for the AI client

### Components

- **MCP Server** (`src/ankify/mcp/`) - FastMCP server exposing `convert_TSV_to_Anki_deck`, the local-only `get_new_input_from_Chrome_extension` and `import_deck_into_Anki_desktop`, and `read_vocabulary_builder_skill`. No resources, no prompts, no Jinja templating. The local server writes the finished deck files to `~/Downloads/ankify`, where everything can be deleted at any time. The Lambda server writes them to `/tmp/ankify` and uploads them to S3. The server state (processed phrases, Anki log) lives in `~/ankify`.
- **Skill tool** (`src/ankify/mcp/skill_tool.py`, tool `read_vocabulary_builder_skill`) - returns the vocabulary-builder skill from `src/ankify/resources/skills/anki-vocabulary-builder/`. A call without arguments returns `SKILL.md`. A call with `reference_files` returns only the listed files from `references/`. The allowed values of `reference_files` are built from that folder at server start, so a new reference file needs no code change. The skill is a tool and not an MCP resource, because the model can call a tool by itself in every MCP client.
- **Google Translate saved phrases** (`src/ankify/google_translate_saved.py`) - reads the `google-translate-*.json` snapshot files written by the Chrome extension, merges them, and tracks the phrases already returned in `~/ankify/processed_saved_phrases.json`. Paths are hardcoded on purpose.
- **Text input** (`src/ankify/text_input.py`) - reads the `text-input-*.json` files written by the Chrome extension, merges them, and tracks the texts already returned in `~/ankify/processed_text_input.json`. The folder both readers use is defined once in `src/ankify/chrome_extension_files.py`.
- **Chrome extension** (`chrome-extension/`) - Manifest V3, plain JavaScript, no build step. The popup (`popup.html`, `popup.js`) is where the app user adds texts. The list logic and the file format live in `text_input_store.js`, the Google Translate page parsing in `saved_page_parser.js`. Both are pure modules without Chrome APIs. Tests run with `node --test chrome-extension/tests/text_input_store.test.js chrome-extension/tests/saved_page_parser.test.js`.
- **Anki desktop import** (`src/ankify/anki_desktop.py`, tool `import_deck_into_Anki_desktop`) - imports the finished deck into the Anki desktop app with Anki's own Python interpreter (the Anki launcher's environment) and syncs it by running Anki as a background-only process that quits by itself. macOS only. Paths and timeouts are hardcoded on purpose. Never touch the real collection in tests; the integration test uses a scratch collection.
- **TTS** (`src/ankify/tts/`) - `TTSManager` orchestrating Azure, AWS Polly, and Edge TTS providers
- **Anki** (`src/ankify/anki/`) - Deck creation with `genanki`
- **Settings** (`src/ankify/settings.py`) - Pydantic configuration
- **Deployment** (`infra/`) - CDK infrastructure as code for AWS deployment

## Development Commands

**All Python tools must be run through `uv run` to ensure the virtual environment is properly activated.** Never invoke `python`, `pytest`, `ruff`, `pip`, or anything like that without uv.

```bash
# Install for development: exactly the versions from uv.lock
uv sync --locked --all-extras

# Update uv.lock to newer releases. uv skips releases younger than 7 days, see [tool.uv] in pyproject.toml
uv lock --upgrade

# Enable the pre-commit hook once per clone. It formats and lints the staged files under src/
git config core.hooksPath .githooks

# Linting and formatting
uv run ruff check src/
uv run ruff format src/

# All Tests (you most probably don't need to run all tests, see below)
uv run pytest

## Fast Tests (if you haven't touched TTS code, skip the TTS tests)
uv run python -m pytest tests/ --ignore=tests/unit/tts/test_tts_providers.py
```

The TTS provider test (`tests/unit/tts/test_tts_providers.py`) calls the real TTS
services and Azure speech-to-text. It takes several minutes. On Linux it requires
GStreamer, because Azure Speech SDK uses it to read MP3 audio. On macOS the test
converts MP3 to PCM with `afconvert` and needs no extra install. The Azure Speech
resource is on the free pricing tier F0, so the test repeats failed calls after a
wait, see `tests/unit/tts/live_api_retries.py`.

GitHub Actions has two workflows. `Tests` (`.github/workflows/test.yml`) runs
format, lint and all tests except the TTS provider test on every push. `TTS
provider test` (`.github/workflows/tts-provider-test.yml`) starts only when a push
to `main` changes a path from the `paths` list in that file, once a week, and on a
manual start. When the TTS code starts to depend on a new file outside `src/ankify/tts/`,
add that file to the `paths` list.

## Rules

### Permissions & Automation

- **Python, pip, tests, etc. execution:** Always through `uv run` or `uv pip`. Do not invoke `python`, `pip`, `pytest`, `ruff` directly.
- **File operations:** Avoid destructive shell commands (`rm`, `mv`, `rmdir`, `chmod`, `chown`). Use the `Edit` / `Write` tools for file content changes.
- **Git:** Read-only. No commits, pushes, checkouts, merges, rebases, or any state-changing operations.
- **AWS/CDK:** Read-only. Inspect with `aws ... list-*`, `aws ... get-*`, `aws ... describe-*`, etc. Use `cdk synth` and `cdk diff` for validation. No `cdk deploy`, no S3 writes, no Lambda updates, etc.
- **Docker:** Build and inspect only. No `docker run`, `docker push`, or container/image management.

### Environment Variables

Only use environment variable with prefix and style: `ANKIFY__` (double underscore for nesting, see `.env.example`). Do not use any other conventional environment variables like `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `AZURE_SUBSCRIPTION_KEY`, `AWS_REGION` etc. Do not invent your own environment variable names.

Default AWS region is `eu-central-1`. Default Azure region is `westeurope`. Better avoid specifying defaults where possible.

### Key Patterns

- Lazy loading of provider libraries (allows partial installations)
- Use modern Python typing: `list[str]` not `List[str]`
- Use relative imports: `from ..logging import get_logger`
- All files you read and write must use UTF-8 encoding
- No `from __future__ import ...`
- Handle errors gracefully; use `tenacity` for connection retries, when appropriate
- Respect library choices in `pyproject.toml`

## Workflow

Always when you change the code, check the tests for regressions, and add new tests when relevant.
