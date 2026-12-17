# Tasks

## 1. Limits per deck

- [x] 1.1 Add the settings for the limits with the decided values. Verify with a test that a setting changes the limit.
- [x] 1.2 Refuse note sides and decks that are too long, before the first TTS request. Verify with tests at the limit and one above it.

## 2. Limits per day

- [x] 2.1 Count characters as Azure bills them. Verify with tests for Latin text, Chinese text, pauses and a text that occurs twice in a deck.
- [x] 2.2 Add the table `daily_usage` and the count in one transaction. Verify with tests for the limit of an app user, the limit of the whole server, the next day, two app users and two decks at the same time.
- [x] 2.3 Use the limits in the convert tool of the public server. Verify over HTTP that a refused deck sends no TTS request and does not count, and that a failed deck counts.

## 3. Texts

- [x] 3.1 Name the limits in the description of the convert tool of the public server, and add the rule for long tables to the skill text. Verify with a test of the tool description.
- [x] 3.2 Hide internal error details on the public server. Verify with a test for an internal error and for a limit error.
- [x] 3.3 Describe the settings in `.env.example` and the limits in `README.md` and `AGENTS.md`.

## 4. Opening the sign-in

- [ ] 4.1 Check the price and the currency on the Azure invoice and set the limit of the whole server. This needs the project owner.
- [ ] 4.2 Remove the fixed list of accounts after the limits work on the real public server. Verify with a test that an unknown account can sign in.
