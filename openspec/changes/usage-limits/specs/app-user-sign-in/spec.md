# Spec Delta

## REMOVED Requirements

### Requirement: Only accounts from a fixed list may use the public server
**Reason**: The limits protect the public server, so every account may sign in.
**Migration**: Remove the setting `ANKIFY__SIGN_IN__ALLOWED_EMAILS`.

## ADDED Requirements

### Requirement: Every account with a confirmed email address may sign in
The public server SHALL accept every account of the sign-in provider whose email address is confirmed.

#### Scenario: Unknown account
- **WHEN** a person with a confirmed email address signs in for the first time
- **THEN** the public server creates an app user and the MCP client can use the tools

#### Scenario: Email address without confirmation
- **WHEN** the sign-in provider does not confirm that the email address belongs to the account
- **THEN** the public server answers every MCP request with status 401
