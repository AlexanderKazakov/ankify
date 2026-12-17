# Tasks

## 1. Async TTS

- [x] 1.1 Add the async interface `TTSClient` with one object per provider. Change AWS Polly to it, and connect the unchanged Edge TTS client through an adapter. Verify with the tests of the text preparation and with fake services.
- [x] 1.2 Write the Azure client on the REST API with `httpx`. Verify with tests for the request headers, the SSML body, status 429, status 400, an empty answer and a connection error.
- [x] 1.3 Make `TTSManager` run the TTS requests in parallel under one limit for the process. Verify with tests for the limit over two decks, for texts that occur twice, for a failed text and for an unknown language.
- [x] 1.4 Change the dependencies: `httpx` for the extra `tts-azure`, and `azure-cognitiveservices-speech` only for the tests. Verify with `uv sync --locked --all-extras`.
- [x] 1.5 Change the TTS provider test to the new clients. Verify by running it against the real services.
- [x] 1.6 Measure how many parallel TTS requests Azure F0 and Edge TTS accept, and set the default limits. Verify that the measured numbers are written next to the defaults.

## 2. Shared server code

- [x] 2.1 Move the server setup, the convert tool and the deck building into their own modules, and make the convert tool async. Verify that the tests of the local server pass.
- [x] 2.2 Check the table before the first TTS request. Verify with tests for an empty side and for a table without valid rows.
- [x] 2.3 Verify that the local server works over stdio with a real MCP client and creates a deck.

## 3. Public server

- [x] 3.1 Add the settings of the public server. Verify with tests for a missing Azure key and for the default listen address.
- [x] 3.2 Add the start module of the public server. Verify over real HTTP that the tool list is right, that a tool call works after a restart, and that a foreign `Host` header is rejected.
- [x] 3.3 Add the deck link with the 24-hour limit and the deletion of old files. Verify with tests for a fresh link, an old link, a path with `../` and a file from before a restart.
- [x] 3.4 Describe the two start modules in `AGENTS.md`, `README.md` and `.env.example`. Verify that the documented start command works.

## 4. Integration check

- [x] 4.1 Create a deck of 100 notes on the public server over HTTP with a simulated Azure service that answers after 0.5 seconds. Verify that it takes under 60 seconds.
- [ ] 4.2 Create a deck of 100 notes on the public server with the real Azure service on the paid tier. Verify that it takes under 60 seconds. This needs the paid tier.
