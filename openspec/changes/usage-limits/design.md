# Design

## Context

See `proposal.md` for the reasons and the values, and `specs/` for the behavior.

How Azure counts characters, from its documentation, read on 2026-12-17:

- Every character of a text counts, also spaces and punctuation.
- A Chinese character counts as two characters. This includes Chinese characters in Japanese and Korean texts.
- The SSML tags count too, except `<speak>` and `<voice>`. Ankify sends the tag `<break>` for a pause. One pause is 21 characters.

## Goals / Non-Goals

**Goals:**

- The count never misses TTS costs. It may count slightly more than Azure bills.

**Non-Goals:**

- A page that shows the usage.
- Paid plans with other limits.

## Decisions

The project owner can change the four answers below. They were open questions in `proposal.md`.

### The limits do not apply to the local server

The app user of the local server pays the own TTS costs. The proposal suggested this answer.

### A day is a calendar day in UTC

"The limit starts again at 00:00 UTC" is one short sentence for the app user. A window of the last 24 hours needs a list of all decks with their times, and the answer "when can I continue" is different for every app user.

### A failed deck counts

The count happens before the first TTS request. Nothing is given back after an error, because Azure can already have billed a part of the texts. It also prevents that a person sends decks that always fail at the end and uses up the limit of the whole server. The price is that an app user loses notes of this day when Azure has a problem.

### The limit of the whole server is 1,000,000 characters per day

This is the number from the proposal, at a price of 15 USD per 1 million characters. The real price must be checked on the Azure invoice. The setting `ANKIFY__USAGE_LIMITS__TTS_CHARACTERS_OF_ALL_PER_DAY` changes the number.

### Storage

The table `daily_usage` has one row per day and app user, with the notes and the TTS characters. The sum over one day is the usage of the whole server.

The check and the count happen in one database transaction. A lock in the database lets only one transaction do this at a time. It takes a few milliseconds. So two decks at the same time cannot both use the same rest of a limit.

### How the AI client gets the limits

- The description of the convert tool of the public server names the numbers.
- The skill text does not name numbers, because both servers return the same skill text. It says that the tool description can name limits, and that a longer table goes into several decks with the same deck name. Anki puts decks with the same name together.

### Error texts

An error text says what the limit is, what is left, and what the AI client can do. Errors that the app user cannot change, such as a problem with the database, are hidden behind a general text. Their details go only to the log.

## Risks / Trade-offs

- [One person creates many accounts] → Each account can use at most 100,000 characters of normal text per day. The limit of the whole server stops the costs.
- [A few app users use up the limit of the whole server, and all others must wait until the next day] → Accepted by the project owner on 2026-12-07.
