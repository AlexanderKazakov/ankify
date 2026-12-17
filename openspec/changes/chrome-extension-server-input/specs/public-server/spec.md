# Spec Delta

## MODIFIED Requirements

### Requirement: The public server offers only tools that need no computer of the app user
The public server SHALL offer the tools `read_vocabulary_builder_skill`, `convert_TSV_to_Anki_deck` and `get_new_input_from_Chrome_extension`. It SHALL NOT offer `import_deck_into_Anki_desktop`.

#### Scenario: The tools are listed
- **WHEN** an MCP client lists the tools of the public server
- **THEN** the list contains `read_vocabulary_builder_skill`, `convert_TSV_to_Anki_deck` and `get_new_input_from_Chrome_extension`
- **AND** the list does not contain `import_deck_into_Anki_desktop`
