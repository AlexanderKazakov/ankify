# Spec Delta

## Purpose

Describes how an app user signs in to the public server, which accounts may sign in, and what the public server stores about an app user.

## ADDED Requirements

### Requirement: Every MCP request needs a valid access token
The public server SHALL answer an MCP request without a valid OAuth access token with status 401. The answer SHALL name the address of the OAuth metadata, so that an MCP client can start the sign-in by itself.

#### Scenario: Request without a token
- **WHEN** an MCP client sends a request without an access token
- **THEN** the public server answers with status 401 and with the address of its OAuth metadata
- **AND** no tool runs

#### Scenario: Request with an invented token
- **WHEN** an MCP client sends a request with a token that the sign-in did not create
- **THEN** the public server answers with status 401

### Requirement: The sign-in follows the OAuth rules of the MCP specification
The public server SHALL support OAuth 2.1 with PKCE and the method S256. It SHALL publish the protected resource metadata. It SHALL accept MCP clients that register themselves, through a client metadata document or through dynamic client registration.

#### Scenario: First connection of an unknown MCP client
- **WHEN** an MCP client that never connected before starts the sign-in
- **THEN** the client can register itself, the app user signs in in the browser, and the client gets an access token

### Requirement: Unused registrations of MCP clients do not stay
The public server SHALL delete the registration of an MCP client when no app user signed in with it. The deletion SHALL happen between one and two hours after the registration. It SHALL refuse a registration that is longer than 8,000 characters. Otherwise a person without sign-in could fill the disk.

#### Scenario: Registration without sign-in
- **WHEN** an MCP client registers itself and no app user signs in with it for two hours
- **THEN** the registration is deleted

#### Scenario: Registration with sign-in
- **WHEN** an app user signed in with an MCP client
- **THEN** the registration stays

### Requirement: The app user confirms the MCP client
The public server SHALL show the app user which MCP client asks for access, before the app user signs in. Without the confirmation the MCP client SHALL get no access.

#### Scenario: The app user does not confirm
- **WHEN** the app user refuses on the confirmation page
- **THEN** the MCP client gets no access token

### Requirement: Only accounts from a fixed list may use the public server
The public server SHALL accept only accounts whose confirmed email address is on the list in the settings. This is temporary until the change `usage-limits` opens the sign-in. The public server SHALL NOT start with an empty list.

#### Scenario: Account on the list
- **WHEN** a person signs in with an account whose email address is on the list
- **THEN** the MCP client can use the tools

#### Scenario: Account not on the list
- **WHEN** a person signs in with an account whose email address is not on the list
- **THEN** the public server answers every MCP request with status 401
- **AND** it creates no app user

#### Scenario: Email address without confirmation
- **WHEN** the sign-in provider does not confirm that the email address belongs to the account
- **THEN** the public server treats the account as not on the list

### Requirement: The public server stores one app user per account
The public server SHALL store an app user at the first accepted request of an account. It SHALL recognize the app user by the account id of the sign-in provider, and not by the email address.

#### Scenario: Second sign-in
- **WHEN** the same account signs in again, also from another MCP client
- **THEN** the requests belong to the same app user

#### Scenario: Changed email address
- **WHEN** an account changes its email address and the new address is on the list
- **THEN** the requests still belong to the same app user
- **AND** the stored email address is the new one

### Requirement: A sign-in survives a restart of the public server
The public server SHALL store the registrations of MCP clients and the sign-ins in the database. The stored tokens SHALL be encrypted.

#### Scenario: Restart
- **WHEN** the public server restarts after an app user signed in
- **THEN** the MCP client continues to work without a new sign-in

### Requirement: The local server needs no sign-in
The local server SHALL work without sign-in and without a database.

#### Scenario: Start of the local server
- **WHEN** the local server starts and neither sign-in settings nor a database exist
- **THEN** all its tools work

### Requirement: The database gets its tables by itself
The public server SHALL bring the tables of its database to the state that its version needs, before it accepts requests. Existing data SHALL stay. A failed table change SHALL stop the start and SHALL leave the database as it was before this change.

#### Scenario: Start with an empty database
- **WHEN** the public server starts with an empty database
- **THEN** all tables exist before the first request

#### Scenario: Start of a newer version
- **WHEN** a version with one more table change starts with a database of the older version
- **THEN** only the new table change runs, and the old data is still there
