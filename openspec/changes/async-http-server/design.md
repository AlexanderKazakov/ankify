# Design

## Context

See `proposal.md` for the reasons and `specs/` for the behavior. This file explains how the code does it.

Three terms are needed:

- **MCP over HTTP.** The MCP client sends each tool call as one HTTP request to the address `/mcp`. The answer comes back in the same HTTP connection. The specification calls this "Streamable HTTP".
- **Async code.** An async function can pause while it waits for the network. Other work runs during the pause, in the same thread. So one Python process can wait for many TTS requests at the same time. A function that blocks the thread stops all other work, so blocking work runs in a separate thread.
- **Azure REST API.** Azure Speech accepts a text as a normal HTTPS request and returns the MP3 bytes. No Azure library is needed for that.

Facts from the Azure documentation, read on 2026-12-17:

- The address is `https://<region>.tts.speech.microsoft.com/cognitiveservices/v1`, method `POST`.
- The body must be SSML. SSML is an XML format for texts that are read aloud. Plain text is not accepted.
- The free tier F0 allows 20 TTS requests per 60 seconds. This limit cannot be raised.
- The paid tier S0 allows 30 TTS requests per second by default.
- Azure asks every program to repeat a request after status 429.

## Goals / Non-Goals

**Goals:**

- Both servers run the same code for the skill tool, the convert tool, TTS and packaging.
- The public server can get sign-in, limits and more tools in later changes without a rewrite.

**Non-Goals:**

- Several processes or several machines. The limit of parallel TTS requests lives in the memory of one process.

## Decisions

### Modules

- `mcp/server_setup.py` creates a FastMCP server with the name, the icon, the instructions and the skill tool.
- `mcp/convert_tool.py` registers the convert tool. The two servers pass in how the finished file becomes the returned link, and the sentence that describes the link.
- `deck_builder.py` turns the table rows into a deck file: check, TTS, packaging.
- `mcp/ankify_mcp_server.py` stays the local server, because the configurations of existing MCP clients name this module.
- `mcp/ankify_public_server.py` is the public server.

Alternative: one module with a switch between local and public. Rejected, because a wrong switch would offer the local tools to the internet.

### One TTS client per provider instead of one per language

Today there is one client object per language. Now one `TTSClient` object serves all languages of its provider. It gets the voice with every call. So the Azure client has one `httpx.AsyncClient`, and that object keeps the open connections and uses them again.

`TTSManager` owns the clients and one `asyncio.Semaphore`. A semaphore is a counter that lets only a fixed number of tasks continue at the same time. A task keeps its place in the counter while it waits before a repeated attempt. So the server sends fewer requests when Azure is busy.

### How the three providers fit the async interface

- Azure: `httpx` is async.
- Edge TTS: the client in `edge_tts.py` keeps its old blocking interface, because the project owner works on that file in a separate session. `edge_tts_adapter.py` runs each call in a thread. The client counts the failed texts in a row and measures the time without audio, and after too much of either it stops the requests. Both belong to one deck. So `TTSManager` asks every client for an object for one deck (`for_one_deck`), and the Edge TTS adapter returns a new object.
- AWS Polly: `boto3` is blocking. Each call runs in a thread with `asyncio.to_thread`.

### The life of the TTS object

The TTS object is created in the FastMCP lifespan. The lifespan is code that FastMCP runs once at server start and once at server stop. At stop it closes the connections.

### Limit of parallel TTS requests

The setting is `ANKIFY__TTS__MAX_PARALLEL_REQUESTS`. The default depends on the TTS provider and is written in `tts_manager.py`, next to the measurement behind it.

### Repeated attempts

The Azure client repeats after the statuses 429, 500, 502, 503, 504 and after connection errors. It makes 6 attempts. The waits grow from 1 to at most 20 seconds and have a random part. The random part prevents that all waiting requests start again in the same moment.

### MCP over HTTP settings

- `stateless_http=True`: the server keeps no memory between two HTTP requests. A restart of the server does not break connected MCP clients. The server loses the ability to send messages outside of an answer. Ankify does not need that.
- `json_response=False`: the answer is a stream of events. The server sends a small keep-alive message every 15 seconds while the deck is built. So no program between the MCP client and the server closes a silent connection.

### Deck link

The address is `/decks/<file name>`. The file name ends with a UUID4, which has 122 random bits. The server answers only for names with the pattern of a deck file name, so a path with `../` can never match.

The age of a deck is the modification time of its file. No database is needed. The answer checks the age, and a background task deletes old files at start and every 10 minutes.

### Settings of the public server

`pydantic-settings` reads them from environment variables with the prefix `ANKIFY__`. The local server keeps its current way.

## Risks / Trade-offs

- [The time target cannot be reached on the free Azure tier] → The resource must move to the paid tier before the public server opens. The code needs no change for that, only the setting of the limit.
- [A large deck makes a small deck wait, because the limit is shared] → With a limit of 8, a deck of 100 notes blocks the others for a few seconds. This is accepted for the first version.
- [A person who gets the link of another person can download that deck] → The link has 122 random bits and works for 24 hours. The deck holds only vocabulary.
