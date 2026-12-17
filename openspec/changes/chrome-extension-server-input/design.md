# Design

## Context

See `proposal.md` for the reasons and `specs/` for the behavior.

Today the extension writes two JSON files per Chrome profile: the texts of the app user, and the saved phrases of Google Translate. Each file always holds the complete current list. The local server compares the files with the list of items that it returned before.

## Goals / Non-Goals

**Goals:**

- The public server uses the same file format and the same rules for new items as the local server.

**Non-Goals:**

- A list of the stored input on a web page.
- Moving the list of returned items from the local server to the public server.

## Decisions

The project owner can change the answers to the open questions below.

### The extension signs in like an MCP client

The extension uses the same OAuth steps as Claude: it reads the metadata of the server, registers itself, opens the sign-in page, and exchanges the code for tokens with PKCE. Chrome offers the function `chrome.identity.launchWebAuthFlow` for the sign-in window.

The extension finds the sign-in page through the metadata of the public server. So its sign-in code stays the same when the project owner chooses a hosted sign-in service instead of Google. Only the permission for the address of that service must be added to the extension.

### Files or upload

The extension uses one place at a time. A connected extension uploads, and an extension that is not connected writes files. Both at once would give the same items two times to an app user who uses both servers.

### Server address

The popup has a field for the address, because the domain of the public server is not known yet. The extension asks Chrome for the access to this one address when the app user connects. When the domain is known, it becomes the default value of the field.

### Storage on the public server

The table `extension_input` has one row per app user, browser and kind of input. The column `content` holds the uploaded JSON as it is. The column `returned_items` holds the items that the tool returned before. A browser is known by the random install id of the extension.

The rules for new items are in two modules that both servers use: `chrome_extension/google_translate_saved.py` and `chrome_extension/text_input.py`. The local server reads and writes files around them. The public server reads and writes the table around them.

### Addresses

- `PUT /extension-input/<install id>/<kind>` stores one list. `<kind>` is `google-translate` or `text-input`.
- `DELETE /extension-input/<install id>` deletes both lists of a browser.

### Length of one answer

Claude accepts about 150,000 characters per tool result. The tool returns at most 50,000 characters of table rows and 50,000 characters of list lines per call. The local server keeps its behavior and returns everything at once.

### Backup and privacy policy

Both stay open tasks for the project owner, because they are decisions and not code. From this change on the database holds personal texts that cannot be created again.

## Risks / Trade-offs

- [An access token in the extension storage is readable for a person who uses the same computer account] → The same is true for the Google cookies in Chrome. "Disconnect" removes the token.
- [A text longer than 150,000 characters does not fit into an answer of Claude] → Accepted. The extension is made for words, phrases and short texts.
