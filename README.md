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

1. Get the code and install the packages. `uv sync --locked` installs exactly the versions from `uv.lock`.

   ```bash
   git clone https://github.com/AlexanderKazakov/ankify.git
   cd ankify
   uv sync --locked
   ```

2. Add Ankify to the configuration of your MCP client, for example Claude Desktop or Cursor. Replace `/path/to/ankify` with the folder from step 1.

   ```json
   {
     "mcpServers": {
       "ankify": {
         "command": "uv",
         "args": [
           "--directory",
           "/path/to/ankify",
           "run",
           "--locked",
           "python",
           "-m",
           "ankify.mcp.ankify_mcp_server"
         ]
       }
     }
   }
   ```

To update Ankify, run `git pull` in its folder and restart the MCP client. uv installs the changed packages at the next start of the server.

## Tools

- `read_vocabulary_builder_skill` - returns the packaged Ankify skill. The AI client reads and follows it to build the vocabulary table. A call without arguments returns `SKILL.md`. A call with `reference_files` returns only the listed reference files, for example the file of one note type and the files of two languages.
- `convert_TSV_to_Anki_deck` - convert a TSV vocabulary table to an `.apkg` file with TTS audio. The AI client should read the skill with `read_vocabulary_builder_skill` before calling this tool. When Edge TTS gives no audio for some texts, the deck still has all the cards, and the result lists the silent texts.
- `import_deck_into_Anki_desktop` - imports the `.apkg` file into the Anki desktop app and syncs it to AnkiWeb, see below.
- `get_new_input_from_Chrome_extension` - returns what the Chrome extension collected since the last call: the phrases you saved in Google Translate as a Markdown table, and the texts you added in the extension as a list. It needs the Chrome extension below.

## Chrome extension: your own texts and Google Translate saved phrases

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

## Automatic import into Anki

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

Edge TTS needs no setup. To use Azure or AWS Polly:

1. Set the credentials of the provider as environment variables or in the file `.env`, see `.env.example`. The server uses Azure when it finds an Azure key. Without an Azure key, it uses AWS Polly when it finds an AWS key. The AWS user needs one IAM permission, see [docs/aws_iam_settings.md](docs/aws_iam_settings.md).
2. For AWS Polly, add `"--extra", "tts-aws"` to the `args` in the configuration of your MCP client, right after `"--locked"`. uv installs the AWS library at the next start of the server. Azure needs no extra.

## Public server (HTTP)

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

To try the public server without a Google account, start it with a stand-in for Google. Its sign-in page shows test accounts, and a click signs one in. This start needs the development tools (`uv sync --locked --all-extras`):

```bash
uv run python -m live_tests.playground
```

[deployment/README.md](deployment/README.md) describes how the public server runs on a Hetzner machine.

## Development

The commands and the rules for development are in [AGENTS.md](AGENTS.md).

## License

MIT
