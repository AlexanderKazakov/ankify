# Proposal

## Why

The public server must know who the app user is. Every deck costs TTS money, so nobody may use the public server without sign-in. Two later changes need the identity too. The change `usage-limits` counts the usage per app user. The change `chrome-extension-server-input` stores the vocabulary input per app user.

The requirement is proper OAuth. A public server without sign-in is not accepted, and a static API key is not accepted. Claude and ChatGPT need OAuth 2.1 with PKCE, protected resource metadata, and client registration through CIMD or DCR. These requirements were checked on 2026-12-04.

This is change 2 of 5 on the way to the public server. The order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## What Changes

- Every MCP request to the public server needs a valid OAuth access token.
- The public server stores the app users in Postgres. This is the first use of Postgres in Ankify. SQLite is not an option.
- At the start only accounts from a fixed list may sign in. The list holds the account of the project owner. This is temporary. The change `usage-limits` opens the sign-in for everybody.
- The local server stays without sign-in.
- The change is built and tested on the developer's computer, with Postgres in a container.

The way of sign-in is not decided. See the first open question.

## Capabilities

### New Capabilities

- `app-user-sign-in`: the OAuth sign-in on the public server, the accounts that may sign in, and the record of an app user in Postgres.

### Modified Capabilities

None.

## Impact

- The start module of the public server gets an OAuth provider of FastMCP.
- A Postgres driver becomes a dependency.
- A Postgres container is needed for development and for the tests. Its image is pinned by version and digest.
- The database gets its first tables.
- New secrets arrive as settings with the prefix `ANKIFY__`.
- `tests/`: tests for requests with and without a valid token, and for accounts on and off the fixed list.

## Open Questions

The conversation about this change starts with an explanation of OAuth for the project owner. The decision about the way of sign-in comes after that explanation.

### 1. Where does the OAuth server run?

FastMCP 3.4.11 supports both options. This was checked on 2026-12-06. The suggestion of that day was option A.

**Option A: Google sign-in through the FastMCP class `GoogleProvider`.**

- The OAuth server that Claude and ChatGPT talk to is a part of the public server. Google only confirms who the person is.
- The OAuth data stays on our machine. It consists of the client registrations and the tokens. FastMCP stores it encrypted through the library `py-key-value-aio`. The installed version 0.4.6 of that library has a store for Postgres. The maturity of that store is not checked. The FastMCP documentation names an encrypted file store as the choice for one machine.
- No hosted sign-in service is needed. One Google OAuth client must be created one time in the Google Cloud console.
- Only people with a Google account can sign in.
- The review of a ChatGPT plugin needs a test account without multi-factor sign-in. With this option the test account is a Google account.

**Option B: a hosted sign-in service, for example WorkOS AuthKit, through the FastMCP class `AuthKitProvider`.**

- The OAuth server runs at the service. The public server only checks the tokens.
- No OAuth data is stored on our machine.
- Sign-in by email is possible, next to sign-in with Google.
- The public server depends on one more outside service. The service has its own account and its own settings.

### 2. What identifies an app user?

The choices are the account id that the sign-in provider gives, or the email address.

### 3. How does the Chrome extension sign in later?

The change `chrome-extension-server-input` needs the same app user identity inside the Chrome extension. The chosen option must allow that.

### 4. How are changes of the database tables applied?

Later changes add tables. The public server needs one way to bring the database of a running machine to the new table layout.
