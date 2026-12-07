# Proposal

## Why

Ankify runs only as a local server over stdio. The goal is a public server that the Claude and ChatGPT apps reach over HTTPS. This change makes the server code ready for that. Its result runs only on the developer's computer.

Three properties of today's code do not fit a public server:

- The TTS requests of one deck run one after another. A deck of 100 notes needs up to 200 TTS requests.
- Every tool call builds a new `TTSManager` with new provider clients. The Azure client opens a new connection for every text. Nothing limits the number of parallel TTS requests over all tool calls together.
- The convert tool returns a file URI. A file URI is useful only when the server runs on the computer of the app user.

This is change 1 of 5 on the way to the public server. The order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## What Changes

All points were decided on 2026-12-07.

- Ankify gets a second start module, the public server. It speaks MCP over HTTP. The local server stays and keeps stdio. Both use the same tool code.
- The public server has the tools `read_vocabulary_builder_skill` and `convert_TSV_to_Anki_deck`. It does not have `import_deck_into_Anki_desktop`, because that tool needs the Anki desktop app on the same computer. The tool `get_new_input_from_Chrome_extension` comes to the public server in the change `chrome-extension-server-input`.
- The public server runs as one Python process.
- `convert_TSV_to_Anki_deck` becomes an async function.
- One TTS object is created at server start and lives as long as the process. It owns one connection pool and one limit of parallel TTS requests for the whole process.
- The TTS requests of one deck run in parallel under that limit.
- The Azure client calls the Azure REST API with `httpx`. The Azure Speech SDK is no longer used for synthesis, because it is blocking.
- The packaging of the deck file runs in a thread. Measured on 2026-12-07 on the developer's Mac: the packaging takes 20 to 30 ms for 100 notes and about 85 ms for 500 notes.
- The local server uses the same async code.
- The public server uses only Azure Speech.
- The public server stores the finished deck file on its disk. The convert tool returns an HTTPS link with a random id in the file name. The link works without sign-in for 24 hours. Then the public server deletes the file. The local server returns a file URI as today.
- Target: a deck of 100 notes finishes in under 60 seconds.

Not in this change: sign-in, Postgres, usage limits, the Hetzner machine. The public server must not be reachable from the internet before the change `oauth-sign-in` is done.

## Capabilities

### New Capabilities

- `public-server`: how Ankify runs as a public server: the start module, MCP over HTTP, and the set of tools.
- `speech-synthesis`: how the TTS requests of a deck run: one shared TTS object, parallel TTS requests under one limit for the process, the time target, and the TTS provider of the public server.
- `deck-delivery`: how the finished deck reaches the app user: a file URI on the local server, and an HTTPS link that is valid for 24 hours on the public server.

### Modified Capabilities

None. The folder `openspec/specs/` is empty.

## Impact

- `src/ankify/mcp/ankify_mcp_server.py`: the tool code that both servers share, the async convert tool, and a new start module for the public server next to this file.
- `src/ankify/tts/`: an async interface for the TTS clients, a `TTSManager` that is created once per process, and a new Azure client on the Azure REST API. The AWS Polly client and the Edge TTS client must fit the async interface.
- `pyproject.toml`: `httpx` becomes a direct dependency. The synthesis no longer needs `azure-cognitiveservices-speech`. The TTS provider test still needs it for speech-to-text.
- `tests/`: the TTS provider test must cover the new Azure client. New tests cover the parallel TTS requests, the deck link and the deletion of old deck files.
- New settings for the public server with the prefix `ANKIFY__`.
- `AGENTS.md` and `README.md`: they describe the two start modules.

## Open Questions

The conversation about this change starts with an explanation of three topics for the project owner: MCP over HTTP, async code in Python, and the Azure REST API. The specs come after that.

- Which value does the limit of parallel TTS requests get? It depends on the request limits of the Azure Speech tier.
- When does the Azure Speech resource move to the paid tier? It is on the free tier F0 today. F0 allows 20 TTS requests per 60 seconds. The time target cannot be reached on F0.
- How do the Edge TTS client and the AWS Polly client fit the async interface? Edge TTS is async inside. The AWS library `boto3` is blocking.
- Which settings does the MCP HTTP transport get? The report `docs/ai_reports/mcp-http-transport-options.md` describes `stateless_http` and `json_response`.
- How does the public server delete the deck files that are older than 24 hours?
