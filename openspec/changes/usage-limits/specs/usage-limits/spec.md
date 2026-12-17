# Spec Delta

## Purpose

Describes the limits of the public server, how the usage is counted, and what the app user gets when a limit is reached. The limits protect the owner of the public server from high TTS costs.

## ADDED Requirements

### Requirement: Limit of characters per note side
The public server SHALL refuse a deck with a note side of more than 100 characters. The error SHALL name the note, the side, its length and the limit.

#### Scenario: Exactly at the limit
- **WHEN** the longest note side of a deck has 100 characters
- **THEN** the deck is created

#### Scenario: One character more
- **WHEN** one note side has 101 characters
- **THEN** the convert tool returns an error that names this note and the limit
- **AND** no TTS request is sent

### Requirement: Limit of notes per deck
The public server SHALL refuse a deck with more than 100 notes. The error SHALL name the number of notes and the limit.

#### Scenario: Exactly at the limit
- **WHEN** a deck has 100 notes
- **THEN** the deck is created

#### Scenario: One note more
- **WHEN** a deck has 101 notes
- **THEN** the convert tool returns an error that names the limit
- **AND** no TTS request is sent

### Requirement: Limit of notes per app user per day
The public server SHALL refuse a deck when the notes of the app user on this day would be more than 500 with this deck. The error SHALL say how many notes are left today and when the count starts again. A day SHALL be a calendar day in UTC.

#### Scenario: The limit is reached
- **WHEN** an app user created 450 notes today and requests a deck of 51 notes
- **THEN** the convert tool returns an error that says that 50 notes are left today
- **AND** a deck of 50 notes is still created

#### Scenario: The next day
- **WHEN** an app user reached the limit yesterday in UTC
- **THEN** the app user can create decks again

#### Scenario: Another app user
- **WHEN** one app user reached the limit
- **THEN** other app users can still create decks

### Requirement: Limit of TTS characters of the whole public server per day
The public server SHALL refuse a deck when the TTS characters of all app users on this day would be more than 1,000,000 with this deck. It SHALL count characters as Azure bills them. A Chinese character counts as two, and the tags for pauses count too.

#### Scenario: The limit is reached
- **WHEN** the deck does not fit into the rest of the limit of this day
- **THEN** the convert tool returns an error that says that the server reached its limit for today
- **AND** no TTS request is sent

### Requirement: Parallel decks cannot pass a limit
The public server SHALL count a deck before its first TTS request. Two decks that are requested at the same time SHALL NOT pass a limit together.

#### Scenario: Two decks at the same time
- **WHEN** 60 notes are left for an app user today and two decks of 40 notes are requested at the same time
- **THEN** one deck is created and the other one is refused

### Requirement: What counts
A deck SHALL count from the moment when its TTS requests start, also when it fails later. A deck that is refused before that moment SHALL NOT count.

#### Scenario: Azure fails
- **WHEN** a deck of 10 notes fails because Azure gives no audio
- **THEN** the 10 notes count for this day

#### Scenario: Wrong table
- **WHEN** a deck is refused because of an unknown language or because of a limit
- **THEN** it does not count

### Requirement: The AI client knows the limits before it builds a deck
The description of the convert tool of the public server SHALL name the limit of characters per note side and the limit of notes per deck.

#### Scenario: The tool description
- **WHEN** an MCP client lists the tools of the public server
- **THEN** the description of the convert tool contains both limits

### Requirement: The local server has no limits
The local server SHALL create decks without these limits.

#### Scenario: Large deck on the local server
- **WHEN** the local server gets a deck of 101 notes
- **THEN** the deck is created
