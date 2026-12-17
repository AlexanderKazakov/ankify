# Spec Delta

## Purpose

Describes how the input that an app user collects in the Chrome extension reaches the public server, how it is stored, and how the AI client gets the new items.

## ADDED Requirements

### Requirement: The app user connects the Chrome extension with the public server
The Chrome extension SHALL offer to connect with a public server. It SHALL use the same sign-in as the MCP clients. The app user SHALL give no password to the extension.

#### Scenario: Connect
- **WHEN** the app user enters the address of the public server in the popup and signs in
- **THEN** the popup shows that the extension is connected with this server

#### Scenario: The sign-in fails
- **WHEN** the app user closes the sign-in window or the account is refused
- **THEN** the popup shows an error, and the extension continues to write files as before

### Requirement: The input goes to one place
The Chrome extension SHALL send its input to the public server while it is connected, and SHALL write no files then. While it is not connected it SHALL write the files for the local server as before.

#### Scenario: A new text while connected
- **WHEN** the extension is connected and the app user adds a text
- **THEN** the public server gets the text in a few seconds
- **AND** no file appears in the Downloads folder

#### Scenario: Never connected
- **WHEN** the app user never connects the extension with a public server
- **THEN** the extension works as before this change

### Requirement: The stored input is the current state of the browser
Each upload SHALL replace the input that the same browser uploaded before. An item that the app user deletes in the extension or removes from the Google Translate list SHALL disappear from the public server with the next upload.

#### Scenario: Deleted text
- **WHEN** the app user deletes a text in the popup of the connected extension
- **THEN** the public server no longer stores this text after the next upload

### Requirement: The input belongs to one app user
The public server SHALL accept an upload only with a valid access token. It SHALL store the input for the app user of this token. No other app user SHALL get it.

#### Scenario: Two app users
- **WHEN** two app users upload input and one of them asks the AI client for new input
- **THEN** the tool returns only the input of this app user

#### Scenario: Upload without a token
- **WHEN** an upload arrives without a valid access token
- **THEN** the public server answers with status 401 and stores nothing

### Requirement: The tool returns each new item once
The tool `get_new_input_from_Chrome_extension` of the public server SHALL return the items that it did not return to this app user before, oldest first. It SHALL mark them as returned. An item that the app user deleted and added again SHALL be new again.

#### Scenario: Second call
- **WHEN** the AI client calls the tool twice and nothing was added in between
- **THEN** the second answer contains no items

#### Scenario: The same text in two browsers
- **WHEN** the app user added the same text in two connected browsers
- **THEN** the tool returns it once

### Requirement: A large list comes in several answers
The tool of the public server SHALL limit the length of one answer, with the table signs, to a length that the Claude apps accept. It SHALL mark only the items of this answer as returned. The answer SHALL say how many new items are left.

#### Scenario: Several thousand saved phrases
- **WHEN** the new items do not fit into one answer
- **THEN** the answer contains the oldest ones and says how many are left
- **AND** the next call returns the next ones

### Requirement: The public server checks an upload
The public server SHALL refuse an upload that is larger than 2 MB or that does not have the format of the extension files.

#### Scenario: Wrong format
- **WHEN** an upload is not in the format of the extension files
- **THEN** the public server answers with status 400, and the input from before stays

### Requirement: The number of browsers is limited
The public server SHALL store the input of at most 10 browsers per app user. The upload of one more browser SHALL replace the browser that sent nothing for the longest time. So a browser that was never disconnected cannot block a new one.

#### Scenario: One browser more
- **WHEN** 10 browsers sent input and another browser of the same app user sends input
- **THEN** the public server stores the new input
- **AND** it deletes the input of the browser with the oldest upload

### Requirement: The app user can delete the stored input
The Chrome extension SHALL offer to disconnect from the public server. The public server SHALL then delete all input that this browser uploaded.

#### Scenario: Disconnect
- **WHEN** the app user disconnects the extension
- **THEN** the public server stores no input of this browser anymore
- **AND** the extension writes the files for the local server again

#### Scenario: Disconnect without internet
- **WHEN** the public server cannot be reached during the disconnect
- **THEN** the popup shows an error and the extension stays connected
