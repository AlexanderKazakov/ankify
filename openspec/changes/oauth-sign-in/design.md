# Design

## Context

See `proposal.md` for the reasons and `specs/` for the behavior.

How the sign-in works, in the order of the steps:

1. Claude calls the public server without a token. The server answers "401, the sign-in is described at this address".
2. Claude reads that address and registers itself. It gets a client id.
3. Claude opens the browser of the app user at the address `/authorize` of our server.
4. Our server shows a page: "This application wants access". The app user confirms.
5. The server sends the browser to the sign-in provider, for example Google. The app user signs in there.
6. The sign-in provider sends the browser back to our server with a code that works one time. Our server exchanges this code for the identity of the app user.
7. Our server sends the browser back to Claude, also with a code that works one time. Claude exchanges it for an access token.
8. Claude sends the access token with every request from now on.

PKCE protects step 7. Claude creates a random secret in step 3 and sends only its hash. In step 7 Claude must show the secret itself. So a stolen code is useless.

## Status of the main decision

**The project owner has not decided between option A (Google) and option B (a hosted sign-in service).** See open question 1 in `proposal.md`.

Option A is built on 2026-12-17, because it was the suggestion and needs no extra service. Only the module `mcp/sign_in.py` and the settings group `ANKIFY__SIGN_IN__` know about Google. For option B these two places change: FastMCP has the class `AuthKitProvider` for it. The app users, the list of accounts, the database and all later changes stay the same.

## Goals / Non-Goals

**Goals:**

- The rest of the code knows only the app user, and not the sign-in provider.

**Non-Goals:**

- Roles, teams, and a page where an app user manages the account.

## Decisions

### What identifies an app user

The account id of the sign-in provider identifies the app user. Google calls it `sub`. An email address can change, and a company can give it to another person later. The table `app_users` has its own id, and all later tables point to that id.

### Where the list of accounts is checked

The check runs with every request and not only at the sign-in. So a removed account loses access at once. The class in `mcp/sign_in.py` checks the token, then the email address, then loads the app user. It puts the id of the app user into the token data, where the tools read it.

### Table changes

The SQL files in `src/ankify/database/migrations/` have a number in the name. At start the public server runs the files that the table `schema_migrations` does not list yet. Each file runs in one transaction. Postgres undoes the whole file when one statement fails. A lock in the database prevents that two servers do this at the same time.

Alternative: the library Alembic. Rejected for now, because it needs SQLAlchemy and a configuration of its own, and the first version has only a few tables.

There is no automatic way back to an older version of the tables. A wrong change is repaired by a new file.

### Postgres driver

`asyncpg`, because it is async and the Postgres store of `py-key-value-aio` needs it too.

### Storage of the OAuth data

FastMCP stores the OAuth data through `py-key-value-aio`. The FastMCP documentation suggests an encrypted file store for one machine. We use the Postgres store of the same library instead. So all data of the public server is in one place, and one backup covers it.

The maturity of this store was an open point. The library itself marks the store as unstable: a later version may change its table. `uv.lock` fixes the version, so this can happen only with an update. The worst result is that all app users sign in again. The tests of this change run the complete sign-in with this store against a real Postgres.

The library never deletes expired rows. The public server deletes them every 10 minutes.

FastMCP encrypts the values with a key that it derives from the client secret of Google. So a copy of the database alone gives no access to tokens. After a change of the client secret every app user must sign in again.

### Development database

`deployment/development/compose.yaml` starts Postgres 18.7 in a container. The version and the digest are fixed. Version 19.0 exists, but it is the first release of a new major version. The tests create a new database for each test and delete it afterwards.

## Risks / Trade-offs

- [The server asks Google with every MCP request whether the token is still valid] → This costs two short requests to Google per MCP request. A deck has only a few MCP requests.
- [Everybody can register an MCP client] → This is needed for Claude and ChatGPT. A registration gives no access. The confirmation page names the client before the app user signs in. The table `used_oauth_clients` lists the clients with a finished sign-in. All other registrations are deleted after one hour.
- [A person sends millions of registrations in one hour] → The disk could still get full. The first version has no limit of requests per second. Caddy can get one when this happens.
- [An account that is not on the list sees only a failed connection in Claude, and no explanation] → Accepted, because the list is temporary and holds only the project owner.
