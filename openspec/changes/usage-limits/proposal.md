# Proposal

## Why

Every deck costs TTS money, because Azure bills by characters. The public server needs limits before the sign-in opens for everybody. The limits protect against two things: a person who uses the public server as a free TTS service, and a person who creates many accounts.

This is change 4 of 5 on the way to the public server. The order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## What Changes

The limits were decided on 2026-12-07:

| Limit | Value |
|---|---|
| Characters per note side | 100 |
| Notes per deck | 100 |
| Notes per app user per day | 500 |
| TTS cost of the whole public server per day | 15, in the currency of the Azure invoice |

- The public server counts characters and not money. At a price of 15 USD per 1 million characters, 15 USD are 1,000,000 characters. The real price and the currency come from the Azure invoice.
- The public server stores the usage in Postgres.
- When a limit is reached, the convert tool returns an error text that names the limit. So the AI client can explain it to the app user.
- When the limits work, the sign-in opens for everybody. The fixed list of accounts from the change `oauth-sign-in` is removed.

The limit of 100 characters fits the intended use, which is words and short phrases. The longest note side in the examples of the skill has 23 characters. This sentence has 90 characters and fits: "I would like to book a table for two people for tomorrow evening at eight o'clock, please."

An app user at the full limit with the longest texts uses 100,000 characters per day. Ten such app users reach the limit of the whole public server.

## Capabilities

### New Capabilities

- `usage-limits`: the limits of the public server, how the usage is counted, and what the app user gets when a limit is reached.

### Modified Capabilities

- `app-user-sign-in`: every account may sign in. The change `oauth-sign-in` introduces this capability.

## Impact

- The convert tool checks the limits before the first TTS request of a deck.
- Postgres gets a table for the usage.
- The skill text and the description of the convert tool name the limits of the note side and of the deck. So the AI client builds decks that fit.
- New settings with the prefix `ANKIFY__` hold the values of the limits.
- `tests/`: tests for every limit, at the limit and one above it.

## Open Questions

- Do the limits of the note side and of the deck apply to the local server too? The suggestion is no.
- What is a day: a calendar day in UTC, or the last 24 hours?
- Does a deck that failed count for the limits?
- How many characters is the limit of the whole public server? The number needs the price and the currency from the Azure invoice.
