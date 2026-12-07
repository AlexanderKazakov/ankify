# Proposal

## Why

Today the Chrome extension writes its input into files in `~/Downloads/ankify`, and the local server reads these files. The public server cannot read files on the computer of the app user. The requirement of 2026-12-03 is that this input moves to a server database per app user.

This is change 5 of 5 on the way to the public server. The order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## What Changes

- The Chrome extension signs in as the app user and uploads its input to the public server. The input is the phrases that the app user saved in Google Translate, and the texts that the app user added in the extension.
- The public server stores the input per app user in Postgres.
- The public server gets the tool `get_new_input_from_Chrome_extension`. It returns the new items of the signed-in app user and marks them as returned.
- The local server keeps reading the files.

## Capabilities

### New Capabilities

- `server-vocabulary-input`: the upload from the Chrome extension, the storage per app user, and the tool that returns the new items on the public server.

### Modified Capabilities

- `public-server`: the public server gets a third tool. The change `async-http-server` introduces this capability.

## Impact

- `chrome-extension/`: sign-in, upload, and the choice between the files and the upload.
- The public server gets an address for the upload, and the tool.
- Postgres gets tables for the input and for the items that were already returned.
- From this change on the database holds data that cannot be created again. Before this change it holds app users, usage counts and maybe OAuth data. If those are lost, every app user signs in again and the usage counts start from zero.
- The public server stores personal text of app users.

## Open Questions

- How does the Chrome extension sign in? The answer depends on the way of sign-in that the change `oauth-sign-in` chooses.
- How does the Chrome extension choose between the files for the local server and the upload to the public server?
- Which backup starts with this change? The choices are described in the open questions of the change `hetzner-deployment`.
- Which privacy policy is needed, and how does an app user delete the stored input?
- How do app users get the Chrome extension?
