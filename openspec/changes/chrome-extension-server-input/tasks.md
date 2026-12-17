# Tasks

## 1. Shared rules for new items

- [x] 1.1 Separate the rules for new items from the reading and writing of files. Verify that the tests of the local server still pass without a change.
- [x] 1.2 Add the limit for the length of one answer to these rules. Verify with tests that the items that did not fit stay new.

## 2. Public server

- [x] 2.1 Add the table `extension_input` and the code that stores, returns and deletes the input. Verify with tests for two app users, two browsers, a deleted text, a text that was added again and two calls at the same time.
- [x] 2.2 Add the addresses for the upload and the deletion. Verify with tests for a missing token, a wrong format and a too large upload.
- [x] 2.3 Add the tool `get_new_input_from_Chrome_extension` to the public server. Verify over HTTP that an upload comes back once through the tool.

## 3. Chrome extension

- [x] 3.1 Write the module for the sign-in and the upload without Chrome functions. Verify with Node.js tests, and verify it against a running public server with a simulated Google service.
- [x] 3.2 Connect the module with the service worker: upload while connected, files while not connected. Verify with Node.js tests with a simulated Chrome.
- [x] 3.3 Add the connection to the popup. Verify the look of the popup in a browser.
- [x] 3.4 Describe the connection in `chrome-extension/README.md`, `AGENTS.md` and `README.md`.

## 4. Real use

These tasks need the project owner or the real public server.

- [ ] 4.1 Connect the extension in a real Chrome with the real public server. Verify that a new text arrives in Claude.
- [ ] 4.2 Decide about the backup of the database and set it up.
- [ ] 4.3 Decide about the privacy policy.
- [ ] 4.4 Decide how app users get the extension, for example through the Chrome Web Store.
