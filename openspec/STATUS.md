# Status of the public server

Written on 2026-12-17, updated on 2026-12-25. The five changes in `openspec/changes/` belong together. Their order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## Where the work stopped

The code of all five changes is written and tested on the developer's computer. It is committed on the branch `public-server` and pushed. On 2026-12-24 `main` was merged into the branch. After the merge, all tests except the TTS provider test passed on Linux with Postgres in Docker, and the TTS provider test passed for Edge TTS. The image of the public server was built and started there too. Nothing runs on the internet yet.

The open tasks are the unchecked lines in the five `tasks.md` files. This command lists them:

```bash
grep -n "\[ \]" openspec/changes/*/tasks.md
```

An independent review found nine problems. All nine are fixed. Each fix in the program has a test.

## What was not tested

- The sign-in with the real Google service. The tests use a simulated Google, and the live tests use a stand-in Google with a real browser.
- The script and the cloud-init file on a real Hetzner machine. They were tested with a simulated `hcloud` and in an Ubuntu container.
- The script `start-version.sh`. It wants an image with a digest from a registry. The live tests start the same containers with `docker compose` directly.
- The two new GitHub workflows. They run for the first time after a push.
- The Chrome extension in the Google Chrome of an app user. The live tests run it in the Chromium of Playwright. They do not cover the question for the permission, the right-click menu and the saved phrases of Google Translate.
- The connection with the Claude apps and with ChatGPT. The live tests use Claude Code as the AI client, and it does not sign in itself there.

## Live tests

The folder `live_tests/` has 26 journeys of an app user. `AGENTS.md` describes the commands and the rule for coding agents. The journeys run against two servers:

- `uv run pytest live_tests` runs 21 of them against the server as a process on the developer's computer. This takes about 40 seconds.
- `uv run pytest live_tests --production-containers` runs 23 of them against the containers of `deployment/production`. This takes about one minute.
- `uv run pytest live_tests --ai-client` runs the 21 journeys of the server process and 3 more, where a real AI model calls the tools. This takes about 70 seconds.

These parts are real in the live tests:

- The server is started by the same code as in production, with Postgres. It runs as a process of its own or in the production containers.
- An MCP client of FastMCP signs in through Chromium and clicks the pages of the sign-in.
- The Chrome extension runs in that Chromium. It connects, signs in and uploads.
- Three small decks get speech from Azure.

Only Google is replaced. `live_tests/stand_in_google.py` answers at the same paths as Google. Its sign-in page shows test accounts, and a click signs one in. The production code has no setting and no switch for it.

The journeys cover these points:

- **Sign-in:** an MCP client signs in and lists the three tools. An account that is not on the list is refused, and an account without a confirmed email address too.
- **End of an access token:** with access tokens of 2 seconds, the MCP client and the extension get new tokens and keep working.
- **Deck:** the link downloads without sign-in. The file has the notes and one MP3 file per note side.
- **Limits:** a deck that is too large, a note side that is too long, and the limit of notes per day.
- **Restart:** a connected MCP client and a deck link work after a restart of the server.
- **Chrome extension:** the AI client gets each added text once. A disconnect deletes the input on the server. The popup shows that the server refuses an account.
- **Foreign host and foreign website:** both are refused.
- **Upload of the extension:** an upload with the largest allowed size arrives, and a larger one is refused.
- **Address with a slash at the end:** the server sends `/mcp/` to `/mcp` at the public address.

`uv run python -m live_tests.playground` starts the server process to try it by hand, without a Google account.

### The production containers

Since 2026-12-25 the same journeys run against the production containers. The run builds the image from the code with `deployment/Dockerfile`. Then it starts Caddy, the public server and Postgres with `deployment/production/compose.yaml`. The file `live_tests/compose.yaml` changes only this:

- Caddy publishes free ports that only this computer reaches. The address is `https://mcp.localhost:<port>`.
- The container of the public server starts the server code of the image through `server_with_stand_in_google.py`. One more container runs the stand-in Google.
- No container starts again by itself.

So these parts of production are tested now:

- The image has all packages and files that the server needs. The server runs there without write access to its file system, as the user `ankify`.
- Caddy gives HTTPS and passes the requests on. The server builds its addresses with `https://`.
- The sign-in works with HTTPS, in the MCP client and in the Chrome extension.
- A deployment removes the container of the server and creates a new one. The decks, the sign-ins and the input of the extension stay.
- The server stops after SIGTERM before Docker kills it.
- The limit of Caddy for the size of a request fits to the limit of the server.
- Caddy sends an address without HTTPS to HTTPS.
- The image starts with its own command and passes its health check. The deployment script waits for this health check.
- No log of the server and of Caddy contains a deck link.

Three errors were put into the code on purpose: a missing `forwarded_allow_ips` in the server, a wrong start command in `Dockerfile`, and a limit of 1 MB in the `Caddyfile`. The journeys against the containers found all three. The journeys against the server process found none of them.

### A real AI model as the AI client

Since 2026-12-25 three journeys run with a real model. In the other journeys the test calls the tools itself. Here Claude Code gets the messages of an app user, and the model decides which tools it calls. So these journeys test the texts that a model reads: the tool names, the tool descriptions, the instructions of the server and the skill.

Claude Code runs there like a chat website: in an empty folder, without its own tools, without the settings and the connectors of the developer, and with the public server as its only MCP server. The test signs in through the browser and gives the access token to Claude Code. The test reads the tool calls from the transcript that Claude Code saves by itself.

The three journeys:

- **Deck:** the model reads the skill first, then the files for the note type and for both languages. It shows the table and builds no deck. After the agreement of the app user it builds the deck with one call and gives the link. The deck has the words and the speech.
- **Chrome extension:** the model reads the skill, gets the input of the extension with one call and shows a table with these words.
- **Limit:** no notes are left for the app user today. The model tries one time, gives no link, and says when the limit starts again.

A run uses the Claude account of the developer. It costs about 0.10 US dollars in the prices of the Claude API with the model `sonnet`, and the end of the run shows the amount. These journeys passed in all 8 runs with this model.

These journeys do not show that the Claude apps or ChatGPT work with the server. Those apps give the model other instructions, and ChatGPT has another model.

### What the live tests found

They found no error in the server. They showed three things:

- The model `haiku` often skips the review of the table. The skill says: show the table, ask the app user, and build the deck only then. With `haiku` the model built the deck in its first answer in 7 of 13 conversations. With `sonnet` it showed the table first in all 20 conversations. The request was the same: make cards for two words. So `sonnet` is the default model of these journeys. The description of the convert tool does not name the review. In an experiment it got one more sentence: "Call this tool only after the user has seen the vocabulary table and has asked for the deck." With it, `haiku` showed the table first in 12 of 12 conversations. The sentence is not in the code. The project owner decides about it.

- The log of the server in the container breaks every line after 80 characters. So a long message is spread over two lines, and a search with `grep` does not find it. The log output of FastMCP does this when the output is not a terminal. The live tests set `COLUMNS=200` for their server. The production containers do not have this. It is not decided how to change it.
- A second request with the same sign-in answer of Google fails with `invalid transaction ID`. This is correct, because every answer works one time. A browser that repeats the request after a network error shows this error page, and the app user must start the sign-in again.

## Edge TTS

The project owner changed `src/ankify/tts/edge_tts.py` in a separate session. That change is the commit `keep the deck when edge tts gives no audio for some texts` on `main`. This branch started from an older version of that commit. The merge of 2026-12-24 brought the final version: the client stops the requests when no text of the deck got audio for 30 seconds, or when the failed requests of the deck took 60 seconds in total. `edge_tts_adapter.py` connects the class `EdgeTTSSingleLanguageClient` of that file with the new code. If that class gets another name or another interface, the adapter must change too.

On 2026-12-17 Edge TTS returned no audio in many calls with its default English voice. Since that commit the client repeats such a call. A text that still gets no audio stays silent, and the deck is built with all its cards. The tool result lists the silent texts.

This work changes the code of that commit in two points:

- The client counts the failed texts in a row over all calls of `synthesize`, because the adapter calls it once per text. `TTSManager` asks every TTS client for an object for one deck (`for_one_deck`). The Edge TTS adapter returns a new object, so the count belongs to one deck.
- The class `TimeWithoutAudio` has a lock, because the TTS requests of a deck run in several threads at the same time. Every adapter creates its own object, so the method `new_deck` is gone.

One point is open for the project owner. The limit of 60 seconds adds the time of every failed request. On `main` the requests run one after another, so 60 seconds are 60 seconds of waiting. On this branch 8 requests run at the same time, so 8 requests that fail together after 8 seconds use up the limit. The deck then stops earlier than after 60 seconds of waiting.

## What the project owner must decide

1. **The way of sign-in.** Google sign-in is built, but only as a provisional choice. The alternative is a hosted sign-in service. See `changes/oauth-sign-in/design.md`. The project owner wanted an explanation of OAuth before this decision.
2. **The answers to the other open questions.** They are in the part "Decisions" of each `design.md`. Examples: a day is a calendar day in UTC, a failed deck counts for the limit, a connected Chrome extension writes no files.
3. **The domain.**
4. **Backup and privacy policy**, before other people use the Chrome extension with the public server.
5. **How the image and the deployment are tested before `main`.** See the next part.

## Nothing goes to `main` before the public server is finished

The project owner decided this on 2026-12-24. The work stays on the branch `public-server` until the public server is finished and tested. There is no push and no pull request to `main` before that.

This has three results:

- The workflow `Tests` starts only for `main` and for pull requests to `main`. So task 1.3 of `oauth-sign-in` stays open. Until then the tests run on the developer's computer with Postgres in Docker.
- The workflow `Build image` starts with a push to `main`. For a test on the real machine, the image must be built another way. One way is to let the workflow start for the branch `public-server` too.
- The workflow `Deploy` has only a manual start. GitHub offers a manual start only for a workflow file that is on the default branch. So the first deployments must run by hand over SSH with `deployment/production/start-version.sh`.

## What comes next

1. Read the changes on the branch `public-server`. The playground of the live tests shows the server at work.
2. Decide the way of sign-in. For Google, create the OAuth client and test the sign-in on the developer's computer. `README.md` describes the start of the public server.
3. Create the Hetzner account, buy the domain and follow `deployment/README.md`.
4. Move the Azure Speech resource to the paid tier and check the price on the invoice.
5. Test with the Claude apps, and then remove the fixed list of accounts (task 4.2 of `usage-limits`).
6. Archive a change with `openspec archive <name>` when all its tasks are done. Archive them in the order from above, because later changes modify the specs of earlier ones.
