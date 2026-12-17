# Spec Delta

## Purpose

Describes Ankify as a public server: how it starts, which protocol it speaks, and which tools it offers. The local server on the computer of the app user stays a separate program.

## ADDED Requirements

### Requirement: The public server speaks MCP over HTTP
The public server SHALL accept MCP requests over Streamable HTTP at the path `/mcp`. It SHALL run as one process. It SHALL be started by its own start module, separate from the local server.

#### Scenario: An MCP client connects
- **WHEN** an MCP client connects to the path `/mcp` of the running public server
- **THEN** the client can list and call the tools

#### Scenario: The public server restarts between two calls
- **WHEN** an MCP client called a tool, the public server restarted, and the client calls a tool again
- **THEN** the second call works without a new connection setup by the client

### Requirement: The public server offers only tools that need no computer of the app user
The public server SHALL offer the tools `read_vocabulary_builder_skill` and `convert_TSV_to_Anki_deck`. It SHALL NOT offer `import_deck_into_Anki_desktop`.

#### Scenario: The tools are listed
- **WHEN** an MCP client lists the tools of the public server
- **THEN** the list contains `read_vocabulary_builder_skill` and `convert_TSV_to_Anki_deck`
- **AND** the list does not contain `import_deck_into_Anki_desktop`

### Requirement: The local server keeps its tools and its start command
The local server SHALL speak MCP over stdio. It SHALL keep its start command and its four tools.

#### Scenario: An existing configuration of an MCP client
- **WHEN** an MCP client starts the local server with the command from `README.md`
- **THEN** the local server offers the same four tools as before this change

### Requirement: The public server is not open to the network by default
The public server SHALL listen only on the address of the own computer, unless a setting names another address.

#### Scenario: Start without a listen address
- **WHEN** the public server starts and no listen address is set
- **THEN** another computer in the network cannot connect to it

### Requirement: The public server rejects foreign host names and web pages
The public server SHALL reject a request whose `Host` header is neither its own public host name nor a name of the own computer. It SHALL reject a request whose `Origin` header names a foreign website.

#### Scenario: Foreign host name
- **WHEN** a request arrives with the header `Host: attacker.example`
- **THEN** the public server answers with an error status and runs no tool

### Requirement: The public server does not start with missing settings
The public server SHALL stop at start with an error that names the missing setting, when a required setting is not set.

#### Scenario: No Azure key
- **WHEN** the public server starts without the Azure subscription key
- **THEN** it stops with an error text that names the missing setting
