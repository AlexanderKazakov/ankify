# Spec Delta

## Purpose

Describes how the TTS requests of a deck run: in parallel, under one limit for the whole process, and with repeated attempts when the TTS provider is busy.

## ADDED Requirements

### Requirement: TTS requests of a deck run in parallel
The server SHALL send the TTS requests of one deck in parallel. It SHALL send one TTS request for each different pair of text and language in the deck.

#### Scenario: The same text twice
- **WHEN** two notes of a deck have the same front text in the same language
- **THEN** the server sends one TTS request for this text and both notes get audio

### Requirement: One limit of parallel TTS requests for the whole process
The server SHALL NOT have more TTS requests open at the same time than the configured limit. The limit SHALL cover all decks that are built at the same time together.

#### Scenario: Two decks at the same time
- **WHEN** two decks are built at the same time and both have more texts than the limit
- **THEN** the number of open TTS requests of both decks together never exceeds the limit

### Requirement: A deck of 100 notes finishes in under 60 seconds
The server SHALL finish a deck of 100 notes with 200 different texts in under 60 seconds, when the TTS provider accepts the configured number of parallel TTS requests.

#### Scenario: 200 different texts
- **WHEN** a deck of 100 notes with 200 different texts is requested from a TTS provider that does not refuse requests
- **THEN** the deck file is ready in under 60 seconds

### Requirement: A busy TTS provider does not fail the deck at once
The server SHALL repeat a TTS request after a growing wait when the TTS provider answers that it got too many requests, when it answers with a server error, or when the connection fails. The server SHALL give up after a fixed number of attempts.

#### Scenario: Too many requests
- **WHEN** Azure answers one TTS request with status 429 and answers the next attempt with audio
- **THEN** the deck is created

#### Scenario: A request that can never work
- **WHEN** Azure answers a TTS request with status 400 or 401
- **THEN** the server does not repeat this TTS request

### Requirement: A failed TTS request fails the whole deck with a clear error
The server SHALL create no deck file when Azure Speech or AWS Polly gives no audio for one text. The error SHALL name the text that failed. The server SHALL stop the other TTS requests of this deck.

#### Scenario: One text fails
- **WHEN** one TTS request of a deck to Azure Speech or AWS Polly fails after all attempts
- **THEN** the tool returns an error that contains the failed text
- **AND** the other TTS requests of this deck are stopped

### Requirement: A text without audio from Edge TTS does not fail the deck
The server SHALL create the deck file with all notes when Edge TTS gives no audio for some texts of the deck. The tool result SHALL list these texts after the link to the deck file. The server SHALL create no deck file when no text of the deck has audio.

#### Scenario: One text without audio
- **WHEN** Edge TTS gives no audio for one text after all attempts, and gives audio for the other texts
- **THEN** the deck file has all notes
- **AND** the tool result names the text without audio

#### Scenario: No audio at all
- **WHEN** Edge TTS gives no audio for every text of a deck
- **THEN** the tool returns an error and no deck file is created

### Requirement: The public server uses only Azure Speech
The public server SHALL use Azure Speech for every language. The local server SHALL choose the TTS provider as before this change: Azure Speech, then AWS Polly, then Edge TTS, depending on which access keys are set.

#### Scenario: AWS keys on the public server
- **WHEN** AWS access keys are set in the environment of the public server
- **THEN** the public server still uses Azure Speech

### Requirement: The TTS texts are checked before the first TTS request
The server SHALL check the whole table before it sends the first TTS request. It SHALL return an error for an unknown language, for an empty note side, and for a table without any valid row.

#### Scenario: Unknown language
- **WHEN** one row names a language without a voice
- **THEN** the tool returns an error that names this language and no TTS request is sent

#### Scenario: No valid row
- **WHEN** no row of the TSV text has four cells
- **THEN** the tool returns an error and no deck file is created
