# Spec Delta

## Purpose

Describes how the finished deck file reaches the app user: as a file on the own computer with the local server, and as a link that works for 24 hours with the public server.

## ADDED Requirements

### Requirement: The local server returns a file URI
The local server SHALL write the deck file to the folder `ankify` in the Downloads folder of the app user. The convert tool SHALL return the file URI of this file.

#### Scenario: Deck on the local server
- **WHEN** the convert tool of the local server finishes
- **THEN** it returns a URI that starts with `file://` and leads to the deck file

### Requirement: The public server returns an HTTPS link
The convert tool of the public server SHALL return a link under the public address of the server. The file name in the link SHALL contain a random id of at least 120 random bits. The link SHALL work without sign-in.

#### Scenario: Download of a deck
- **WHEN** a person opens the link in a browser
- **THEN** the browser downloads the deck file with the ending `.apkg`

### Requirement: The link works for 24 hours
The public server SHALL answer a request for a deck link with the deck file during 24 hours after the deck was created. After that time it SHALL answer with status 404.

#### Scenario: Old link
- **WHEN** a person opens a link 24 hours and one minute after the deck was created
- **THEN** the public server answers with status 404

### Requirement: The public server deletes old deck files
The public server SHALL delete each deck file from its disk at most one hour after its link stopped working. This SHALL also work for files that were created before a restart.

#### Scenario: Restart
- **WHEN** a deck file is older than 25 hours and the public server starts
- **THEN** the public server deletes the file

### Requirement: The deck address gives access to deck files only
The public server SHALL NOT return any other file through the deck address. It SHALL give no list of the deck files.

#### Scenario: Path to another file
- **WHEN** a request names a file outside the decks folder, for example with `../`
- **THEN** the public server answers with status 404
