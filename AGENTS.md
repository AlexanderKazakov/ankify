# Ankify - AI Coding Agent Guide


## Project Overview

Ankify converts vocabulary tables into Anki decks with text-to-speech audio. It runs as a local MCP server (stdio) that exposes the deck-building tool and a tool that returns the vocabulary-builder skill. The AI client builds the vocabulary table by following the skill, then calls the tool. The local server also exposes a tool that returns the input collected by the Chrome extension: the phrases the app user saved in Google Translate, and the texts the app user added in the extension.

A second start module is the public server. It speaks MCP over HTTP for the Claude and ChatGPT websites. The plans for it are in `openspec/changes/`.

**Data flow:** Vocabulary Table (TSV, built by the AI client following the skill) → TTS → Audio Files → Anki Deck (.apkg) → `import_deck_into_Anki_desktop` tool: import into the Anki desktop app → sync to AnkiWeb

**Chrome extension input flow:** Google Translate: the extension reads translate.google.com/saved → `~/Downloads/ankify/google-translate-<id>.json`. Own texts: the app user adds text in the extension popup or through its right-click menu → `~/Downloads/ankify/text-input-<id>.json`. Both → `get_new_input_from_Chrome_extension` tool → Markdown table and numbered list for the AI client. An extension that is connected with a public server uploads the same JSON to `/extension-input/<id>/<kind>` and writes no files.

### Components

- **Local server** (`src/ankify/mcp/ankify_mcp_server.py`) - FastMCP server over stdio exposing `convert_TSV_to_Anki_deck`, `get_new_input_from_Chrome_extension`, `import_deck_into_Anki_desktop` and `read_vocabulary_builder_skill`. No resources, no prompts, no Jinja templating. The server writes the finished deck files to the folder `ankify` in Downloads, where everything can be deleted at any time. The server state (processed phrases, the Anki library) lives in `~/ankify`. Tool names, descriptions and results must not depend on the operating system. Do not rename this module: the configurations of MCP clients contain its name.
- **Public server** (`src/ankify/mcp/ankify_public_server.py`) - the same FastMCP tools over HTTP at `/mcp`, without `import_deck_into_Anki_desktop`, which needs the computer of the app user. It uses only Azure TTS. It returns an HTTPS link to the deck file, which works for 24 hours (`deck_links.py`). Its settings are in `public_server_settings.py`. It runs as one process, because the limit of parallel TTS requests lives in the memory of the process.
- **Sign-in on the public server** (`src/ankify/mcp/sign_in.py`) - every MCP request needs an OAuth access token. This module is the only place that knows the sign-in provider. The rest of the code asks `current_app_user_id()`. The sign-in with Google is provisional, see `openspec/changes/oauth-sign-in/design.md`.
- **Usage limits of the public server** (`src/ankify/usage_limits.py`) - limits per note side, per deck, per app user and day, and for the TTS characters of all app users per day. A deck is counted before its first TTS request, and a failed deck stays counted. The local server has no limits. The convert tool raises `ToolError` for errors that the AI client can act on. The public server hides all other error texts.
- **Database of the public server** (`src/ankify/database/`) - Postgres through `asyncpg`. The public server runs the missing SQL files from `migrations/` at start. Never change a file that is already on `main`. Add a new file with the next number. The local server has no database.
- **Shared server code** (`src/ankify/mcp/server_setup.py`, `src/ankify/mcp/convert_tool.py`, `src/ankify/deck_builder.py`) - the parts that both servers use. Code for both servers belongs here and not into one of the two start modules.
- **Skill tool** (`src/ankify/mcp/skill_tool.py`, tool `read_vocabulary_builder_skill`) - returns the vocabulary-builder skill from `src/ankify/resources/skills/anki-vocabulary-builder/`. A call without arguments returns `SKILL.md`. A call with `reference_files` returns only the listed files from `references/`. The allowed values of `reference_files` are built from that folder at server start, so a new reference file needs no code change. The skill is a tool and not an MCP resource, because the model can call a tool by itself in every MCP client.
- **Google Translate saved phrases** (`src/ankify/chrome_extension/google_translate_saved.py`) - reads the `google-translate-*.json` snapshot files written by the Chrome extension, merges them, and tracks the phrases already returned in `~/ankify/processed_saved_phrases.json`.
- **Text input** (`src/ankify/chrome_extension/text_input.py`) - reads the `text-input-*.json` files written by the Chrome extension, merges them, and tracks the texts already returned in `~/ankify/processed_text_input.json`. The folder both readers use is found once, in `src/ankify/chrome_extension/files.py`.
- **Extension input on the public server** (`src/ankify/chrome_extension/server_input.py`, `src/ankify/mcp/extension_upload.py`) - stores the uploaded JSON per app user and browser in Postgres. The rules for new items are `select_new_phrases` and `select_new_texts` in the two modules above. Both servers use them. The tool itself is in `src/ankify/mcp/extension_input_tool.py`.
- **Downloads folder** (`src/ankify/platforms/downloads.py`) - lists the places where the folder `ankify` may be: the Downloads folder the system reports, `~/Downloads`, the download folder set in Chrome. Decks go to the first one. The extension files are read from the first one that has some.
- **Platforms** (`src/ankify/platforms/`) - the only place with code for one operating system: one class each for Linux, macOS and Windows. Everything else asks `current_platform()` and never checks `sys.platform`.
- **Chrome extension** (`chrome-extension/`) - Manifest V3, plain JavaScript, no build step. The popup (`popup.html`, `popup.js`) is where the app user adds texts. The list logic and the file format live in `text_input_store.js`, the Google Translate page parsing in `saved_page_parser.js`. The sign-in and the upload to a public server live in `public_server.js`. These three are pure modules without Chrome APIs. Tests run with `node --test chrome-extension/tests/*.test.js`.
- **Anki desktop import** (`src/ankify/anki_desktop/`, tool `import_deck_into_Anki_desktop`) - imports the finished deck and syncs it without starting Anki. It uses Anki's own library (`anki` from PyPI) in the version of the installed Anki, in a separate environment in `~/ankify/anki-library`. `runs_with_anki_library/` runs in that environment, so it must not import ankify. The AnkiWeb sync key must not get into logs or results. A full sync is always the user's decision in Anki. Never touch the real collection in tests, use scratch collections.
- **Deployment of the public server** (`deployment/`) - the image, the containers for the Hetzner machine and the script that creates the machine. `deployment/README.md` describes the steps. Every image is fixed by version and digest. All secrets are in one file on the machine. A new setting of the public server must also be added to `deployment/production/compose.yaml`, because each container gets only the settings that are listed there.
- **Live tests** (`live_tests/`) - journeys of an app user against the real public server. A real MCP client signs in through a real Chromium. The Chrome extension runs in that Chromium. A few small decks get real speech from Azure. Only Google is replaced, by `stand_in_google.py`: its sign-in page shows test accounts, and a click signs one in. `server_with_stand_in_google.py` starts the unchanged server code with the addresses of the stand-in. The production code must not get a setting or a switch for these tests. The same journeys run against two servers. Without an option the server is a process on this computer (`server_process.py`). With `--production-containers` it is the containers of `deployment/production`: the image built from the code, Caddy with HTTPS and Postgres (`production_containers.py`). `live_tests/compose.yaml` holds the few changes of the production compose file for a test run. A journey uses the server only through the class `LiveServer`, so it works with both. With `--ai-client` three more journeys run (`test_ai_client.py`). In them a real AI model is the AI client: Claude Code gets the messages of an app user, and the model calls the tools by itself (`claude_code.py`). `playground.py` starts the server process to try it by hand.
- **TTS** (`src/ankify/tts/`) - `TTSManager` orchestrating Azure, AWS Polly, and Edge TTS providers. The code is async. The server creates one `TTSManager` at start. It owns the connections and the limit of parallel TTS requests for all decks together. Azure TTS uses the Azure REST API over `httpx`. Only the tests use the Azure Speech SDK. Edge TTS sometimes closes the connection without any audio. The `edge-tts` library repeats the request. Texts that still fail get no audio, the deck is built anyway, and the tool result lists the silent texts. When no text of the deck got audio for 30 seconds, or when the failed requests of the deck took 60 seconds in total, the remaining texts are not requested. Requests that fail at the same time count each with their own time. The deck fails only when there is no audio at all. With Azure and AWS Polly, one failed text fails the whole deck.
- **Anki** (`src/ankify/anki/`) - Deck creation with `genanki`
- **Settings** (`src/ankify/settings.py`) - Pydantic configuration

## Development Commands

**All Python tools must be run through `uv run` to ensure the virtual environment is properly activated.** Never invoke `python`, `pytest`, `ruff`, `pip`, or anything like that without uv.

```bash
# Install for development: exactly the versions from uv.lock
uv sync --locked --all-extras

# Update uv.lock to newer releases. uv skips releases younger than 7 days, see [tool.uv] in pyproject.toml
uv lock --upgrade

# Enable the pre-commit hook once per clone. It formats and lints the staged files under src/
git config core.hooksPath .githooks

# Start Postgres for the public server and for its tests. Without it these tests are skipped
docker compose -f deployment/development/compose.yaml up -d --wait

# Run the public server on http://localhost:8000/mcp. It needs the settings from .env.example
uv run python -m ankify.mcp.ankify_public_server

# Linting and formatting
uv run ruff check src/
uv run ruff format src/

# All Tests (you most probably don't need to run all tests, see below)
uv run pytest

## Fast Tests (if you haven't touched TTS code, skip the TTS tests)
uv run python -m pytest tests/ --ignore=tests/unit/tts/test_tts_providers.py

# One test directory, one test file or one test
uv run pytest tests/path/to/test_directory -v
uv run pytest tests/path/to/test_file.py -v
uv run pytest tests/path/to/test_file.py::test_name -v

# Once per computer: the browser for the live tests
uv run playwright install --no-shell chromium

# Live tests of the public server. They need Postgres. `uv run pytest` does not run them
uv run pytest live_tests

# The same live tests against the production containers. They need Docker and no other Postgres
uv run pytest live_tests --production-containers

# The live tests with the journeys of a real AI model. They need Claude Code with a sign-in
uv run pytest live_tests --ai-client

# The public server with a stand-in for Google on http://localhost:8000/mcp, to try it by hand
uv run python -m live_tests.playground
```

The TTS provider test (`tests/unit/tts/test_tts_providers.py`) calls the real TTS
services and Azure speech-to-text. It takes several minutes. On Linux it requires
GStreamer, because the Azure Speech SDK of the test uses it to read MP3 audio. On macOS the test
converts MP3 to PCM with `afconvert` and needs no extra install. The Azure Speech
resource is on the free pricing tier F0, so the test repeats failed calls after a
wait, see `tests/unit/tts/live_api_retries.py`.

```bash
# GStreamer for the TTS provider test on Ubuntu and Debian
sudo apt-get install -y libgstreamer1.0-0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good
```

Microsoft documents the GStreamer setup for Linux and Windows:
https://learn.microsoft.com/azure/ai-services/speech-service/how-to-use-codec-compressed-audio-input-streams

The live tests (`live_tests/`) take about 40 seconds with the server process and
about one minute with the production containers. Three of them send a few short
texts to Azure Speech and are skipped without the Azure key. A failed test leaves
pictures and the HTML of its browser pages and a Playwright trace in
`live_tests/results/<test name>/`. The log of the server is
`live_tests/results/server.log`, and pytest prints the part of the failed test.
`--show-browser` shows the browser window. The browser of the tests reaches only this
computer. The live tests do not cover the real Google sign-in, the Claude apps and
ChatGPT. GitHub Actions does not run them.

With `--production-containers` the run builds the image first. The first build takes
some minutes, a later one a few seconds. The address is `https://mcp.localhost:<port>`,
and only this computer reaches it. Caddy signs the certificate itself. The HTTP clients
of the tests check it, and the browser of the tests accepts every certificate. Every
run starts with empty volumes and removes its containers, networks and volumes at the
end. The logs of all containers stay in `live_tests/results/`. All runs use the same
names for their containers, so only one such run can work on a computer at a time. A
second run removes the containers of the first one. Docker changes a network
interface of the computer for every container that starts or ends. Chromium then
closes its HTTP/2 connections, and a request that is open at this moment fails with
`ERR_NETWORK_CHANGED`. So `production_containers.py` waits 3 seconds after such a
change. A new method that starts or removes a container must do the same. These
journeys do not cover `start-version.sh`, the two workflows of the public server, the
Hetzner machine and a certificate from a real certificate authority.

With `--ai-client` three more journeys run. In the other live tests the test calls
the tools itself. Here a real model decides which tools it calls. So these journeys
show whether the tool names, the tool descriptions, the instructions of the server
and the skill lead a model to the right steps. They check the tool calls and the
deck, and not the words of the model. Claude Code runs like a chat website and not
like a coding agent: in an empty folder, without its own tools, without the settings
and the connectors of the person, and with the public server as its only MCP server.
It does not sign in itself. The test gives it the access token of a sign-in through
the browser. Claude Code saves a transcript of every conversation in
`~/.claude/projects/`, and the test reads the tool calls from that file. Each journey
writes its conversation to `live_tests/results/<test name>/conversation-1.md`. The
transcript of a passed journey is removed. The transcript of a failed journey stays,
and the report names the file. These journeys take about 30 seconds and use the
Claude account of this computer. The end of the run shows the cost in the prices of
the Claude API, about 0.10 US dollars with the default model `sonnet`.
`--ai-client-model` takes another model, for example `haiku`. The model `haiku`
builds the deck without the review of the table in about half of the conversations,
so the first journey often fails with it. The answers of a model are different in
every run. So a journey can fail without a change in the code. Read the
conversation before you change something. These journeys run only with the server
process.

GitHub Actions has two workflows for tests. `Tests` (`.github/workflows/test.yml`) runs
format, lint and all tests except the TTS provider test on every push to `main`
and on every pull request. `TTS
provider test` (`.github/workflows/tts-provider-test.yml`) starts only when a push
to `main` changes a path from the `paths` list in that file, once a week, and on a
manual start. When the TTS code starts to depend on a new file outside `src/ankify/tts/`,
add that file to the `paths` list.

Two more workflows belong to the public server. `Build image` builds the container image
after a push to `main`. `Deploy` starts one version on the machine. Only a person starts
`Deploy`.

## Rules

### Permissions & Automation

- **Python, tests, etc. execution:** Always through `uv run`. Do not invoke `python`, `pip`, `pytest`, `ruff` directly.
- **Packages:** Install packages only with `uv sync --locked`. It takes exactly the versions from `uv.lock`. Do not use `uv pip install`: it ignores `uv.lock` and takes the newest versions. The code of the Anki desktop import is the one exception. The version of the Anki library comes from the installed Anki, so `uv.lock` cannot hold it.
- **File operations:** Avoid destructive shell commands (`rm`, `mv`, `rmdir`, `chmod`, `chown`). Use the `Edit` / `Write` tools for file content changes.
- **Git:** Follow the instructions. By default, do not commit or push. When asked, you can do whatever you need to accomplish the task, except really desctructive irreversible operations, of course.

### Environment Variables

Only use environment variable with prefix and style: `ANKIFY__` (double underscore for nesting, see `.env.example`). Do not use any other conventional environment variables like `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `AZURE_SUBSCRIPTION_KEY`, `AWS_REGION` etc. Do not invent your own environment variable names.

Default AWS region is `eu-central-1`. Default Azure region is `westeurope`. Better avoid specifying defaults where possible.

### Key Patterns

- `edge-tts` is a normal dependency, because Edge TTS is the default TTS provider. The libraries of Azure and AWS Polly are the extras `tts-azure` and `tts-aws`. Import them only where they are used, so the server starts without them.
- Use modern Python typing: `list[str]` not `List[str]`
- Use relative imports: `from ..logging import get_logger`
- All files you read and write must use UTF-8 encoding
- No `from __future__ import ...`
- Handle errors gracefully; use `tenacity` for connection retries, when appropriate
- Respect library choices in `pyproject.toml`

## Workflow

Always when you change the code, check the tests for regressions, and add new tests when relevant.

After a change of the public server, the sign-in, the usage limits, the database, the Chrome extension or `uv.lock`, also run the live tests and fix what they find. After a change of `deployment/Dockerfile`, `deployment/production/`, `.dockerignore`, `uv.lock` or the packages in `pyproject.toml`, run them with `--production-containers` too. Run them this way also before a deployment. After a change of something that the AI client reads, run them with `--ai-client` too: a tool name, a tool description, a tool result, an error text for the AI client, the instructions of the server, or a file of the skill. When a change adds something that an app user or an AI client can see on the public server, add a journey to `live_tests/`.
