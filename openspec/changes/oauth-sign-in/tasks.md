# Tasks

## 1. Database

- [x] 1.1 Add the Postgres container for development. Verify that it starts and that its digest is the one published on GitHub.
- [x] 1.2 Open the database at server start and run the missing table changes. Verify with tests for an empty database, a second start, a new table change, a failed table change and two starts at the same time.
- [ ] 1.3 Run the database tests in GitHub Actions with a Postgres service container. Verify that the tests fail there and are not skipped when the database is missing.

## 2. App users

- [x] 2.1 Add the table `app_users` and the code that finds or creates an app user. Verify with tests for a new account, a known account, a changed email address and two parallel first requests.

## 3. Sign-in

- [x] 3.1 Add the sign-in with Google as the provisional option A, with the settings for it. Verify with a test that runs the complete OAuth flow with a simulated Google service.
- [x] 3.2 Accept only accounts from the list. Verify with tests for an account on the list, an account not on the list and an email address without confirmation.
- [x] 3.3 Store the OAuth data encrypted in Postgres and delete expired rows. Verify with tests that a sign-in survives a restart and that no token is readable in the table.
- [x] 3.4 Require the sign-in for every MCP request. Verify with tests for a missing token and an invented token.
- [x] 3.5 Describe the sign-in settings and the development database in `AGENTS.md`, `README.md` and `.env.example`. Verify that the documented commands work.

## 4. Decision and real accounts

- [ ] 4.1 The project owner decides between option A and option B after an explanation of OAuth. Verify that the decision is written in `design.md`.
- [ ] 4.2 The project owner creates the OAuth client in the Google Cloud console, if option A stays. Verify that a sign-in with the real Google service works on the developer's computer.
