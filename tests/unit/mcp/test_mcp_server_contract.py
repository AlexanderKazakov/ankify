import json
import importlib
import re
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from ankify.mcp import skill_tool as skill_tool_module


@pytest.fixture
def mcp_server(monkeypatch):
    # Import the server as it runs in Lambda, so that the tests never touch the
    # developer's own folders.
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "pytest")
    return importlib.import_module("ankify.mcp.ankify_mcp_server")


RUSSIAN_INSTRUCTIONS = "references/language-specific-instructions/Russian.md"
BASIC_NOTE_TYPE = "references/note-type-basic.md"


def _only_text_of(result) -> str:
    """The text of a tool result that must carry its text exactly once."""
    assert result.structured_content is None
    assert len(result.content) == 1
    return result.content[0].text


@pytest.mark.asyncio
async def test_skill_tool_without_arguments_returns_only_the_main_file(mcp_server):
    async with Client(mcp_server.mcp) as client:
        result = await client.call_tool("read_vocabulary_builder_skill", {})

    text = _only_text_of(result)
    assert text.startswith('<file path="SKILL.md">\n')
    assert text.count("<file path=") == 1
    assert "# Anki Vocabulary Builder" in text
    assert "convert_TSV_to_Anki_deck" in text
    # The text of the reference files is not part of the main file.
    assert 'never replace the letter "ё" with "е"' not in text


@pytest.mark.asyncio
async def test_skill_tool_returns_only_the_requested_reference_files(mcp_server):
    async with Client(mcp_server.mcp) as client:
        result = await client.call_tool(
            "read_vocabulary_builder_skill",
            {"reference_files": [RUSSIAN_INSTRUCTIONS, BASIC_NOTE_TYPE]},
        )

    text = _only_text_of(result)
    assert re.findall(r'<file path="([^"]+)">', text) == [
        RUSSIAN_INSTRUCTIONS,
        BASIC_NOTE_TYPE,
    ]
    assert 'never replace the letter "ё" with "е"' in text
    assert "# Anki Vocabulary Builder" not in text


@pytest.mark.asyncio
async def test_skill_tool_lists_the_reference_files_as_allowed_values(mcp_server):
    async with Client(mcp_server.mcp) as client:
        tools = await client.list_tools()

    skill_tool = next(
        tool for tool in tools if tool.name == "read_vocabulary_builder_skill"
    )
    parameter = skill_tool.inputSchema["properties"]["reference_files"]

    assert parameter["items"]["enum"] == skill_tool_module.reference_file_paths()
    # SKILL.md has exactly one way to be read: the call without arguments.
    assert "SKILL.md" not in parameter["items"]["enum"]
    assert "reference_files" not in skill_tool.inputSchema.get("required", [])
    assert skill_tool.annotations.readOnlyHint is True
    assert skill_tool.outputSchema is None


@pytest.mark.asyncio
async def test_skill_tool_rejects_a_file_outside_the_allowed_values(mcp_server):
    async with Client(mcp_server.mcp) as client:
        for path in ["SKILL.md", "references/../SKILL.md", "references/missing.md"]:
            with pytest.raises(ToolError):
                await client.call_tool(
                    "read_vocabulary_builder_skill", {"reference_files": [path]}
                )


@pytest.mark.asyncio
async def test_skill_is_not_exposed_as_a_resource(mcp_server):
    async with Client(mcp_server.mcp) as client:
        resources = await client.list_resources()
        resource_templates = await client.list_resource_templates()

    assert resources == []
    assert resource_templates == []


@pytest.mark.asyncio
async def test_public_tools_are_registered_and_point_to_the_skill_tool(mcp_server):
    async with Client(mcp_server.mcp) as client:
        tools = await client.list_tools()
        instructions = client.initialize_result.instructions

    tools_by_name = {tool.name: tool for tool in tools}

    assert set(tools_by_name) == {
        "read_vocabulary_builder_skill",
        "convert_TSV_to_Anki_deck",
    }
    assert (
        "read_vocabulary_builder_skill"
        in tools_by_name["convert_TSV_to_Anki_deck"].description
    )
    assert "read_vocabulary_builder_skill" in instructions


@pytest.mark.asyncio
async def test_convert_tool_returns_uploaded_deck_uri(
    mcp_server, monkeypatch, tmp_path
):
    captured_vocab_count = 0
    captured_deck_name = ""
    captured_note_type = ""

    def fake_synthesize_audio(vocab_entries, audio_dir: Path) -> None:
        nonlocal captured_vocab_count
        captured_vocab_count = len(vocab_entries)
        assert audio_dir.exists()
        # The temporary audio folder must not be inside the decks directory.
        assert tmp_path not in audio_dir.parents

    def fake_package_anki_deck(
        vocab_entries,
        decks_directory: Path,
        deck_name: str,
        note_type: str,
    ) -> Path:
        nonlocal captured_deck_name, captured_note_type
        captured_deck_name = deck_name
        captured_note_type = note_type
        assert len(vocab_entries) == captured_vocab_count
        assert decks_directory == tmp_path
        return tmp_path / "deck.apkg"

    def fake_upload_to_s3_if_lambda(local_path: Path) -> str:
        assert local_path == tmp_path / "deck.apkg"
        return "file:///tmp/deck.apkg"

    monkeypatch.setattr(mcp_server, "decks_directory", tmp_path)
    monkeypatch.setattr(mcp_server, "synthesize_audio", fake_synthesize_audio)
    monkeypatch.setattr(mcp_server, "package_anki_deck", fake_package_anki_deck)
    monkeypatch.setattr(
        mcp_server,
        "_upload_to_s3_if_lambda",
        fake_upload_to_s3_if_lambda,
    )

    async with Client(mcp_server.mcp) as client:
        result = await client.call_tool(
            "convert_TSV_to_Anki_deck",
            {
                "tsv_vocabulary": "Hello\tHallo\tEnglish\tGerman",
                "note_type": "basic",
                "deck_name": "Contract Test Deck",
            },
        )

    assert result.data == "file:///tmp/deck.apkg"
    assert captured_vocab_count == 1
    assert captured_deck_name == "Contract Test Deck"
    assert captured_note_type == "basic"


def test_decks_go_to_downloads_locally_and_to_tmp_in_lambda(mcp_server):
    assert mcp_server._decks_directory(running_in_lambda=False) == (
        Path("~/Downloads/ankify").expanduser().resolve()
    )
    assert mcp_server._decks_directory(running_in_lambda=True) == Path("/tmp/ankify")


def test_package_anki_deck_creates_the_decks_directory(
    mcp_server, monkeypatch, tmp_path
):
    class FakeAnkiDeckCreator:
        def __init__(self, output_file: Path, deck_name: str, note_type: str):
            self.output_file = output_file

        def write_anki_deck(self, vocab_entries) -> None:
            self.output_file.write_bytes(b"apkg")

    monkeypatch.setattr(mcp_server, "AnkiDeckCreator", FakeAnkiDeckCreator)
    decks_directory = tmp_path / "Downloads" / "ankify"

    output_file = mcp_server.package_anki_deck([], decks_directory, "My Deck", "basic")

    assert output_file.parent == decks_directory
    assert output_file.name.startswith("My_Deck-")
    assert output_file.suffix == ".apkg"
    assert output_file.read_bytes() == b"apkg"


@pytest.mark.asyncio
async def test_local_only_tool_is_not_registered_in_lambda(mcp_server):
    # The fixture sets AWS_LAMBDA_FUNCTION_NAME before the server module is imported.
    async with Client(mcp_server.mcp) as client:
        tools = await client.list_tools()

    tool_names = {tool.name for tool in tools}

    assert "get_new_input_from_Chrome_extension" not in tool_names
    assert "import_deck_into_Anki_desktop" not in tool_names


@pytest.fixture
def local_server(mcp_server, monkeypatch, tmp_path):
    from fastmcp import FastMCP

    from ankify import chrome_extension_files, google_translate_saved, text_input

    monkeypatch.setattr(
        chrome_extension_files,
        "EXTENSION_FILES_DIRECTORY",
        tmp_path / "Downloads" / "ankify",
    )
    monkeypatch.setattr(
        google_translate_saved,
        "PROCESSED_PHRASES_FILE",
        tmp_path / "ankify" / "processed_saved_phrases.json",
    )
    monkeypatch.setattr(
        text_input,
        "PROCESSED_TEXTS_FILE",
        tmp_path / "ankify" / "processed_text_input.json",
    )
    server = FastMCP(name="Ankify local test")
    mcp_server.register_local_only_tools(server)
    return server


def _write_snapshot(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "schema": 1,
        "account": "person@example.com",
        "fetched_at": "2026-10-06T10:00:00.000Z",
        "row_count": len(rows),
        "rows": [
            {
                "id": f"id-{index}",
                "source_language": source_language,
                "target_language": target_language,
                "source_text": source_text,
                "target_text": target_text,
                "saved_at": f"2026-10-0{index + 1}T00:00:00.000Z",
            }
            for index, (
                source_language,
                target_language,
                source_text,
                target_text,
            ) in enumerate(rows)
        ],
    }
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")


def _write_text_input(path: Path, texts: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = {
        "schema": 1,
        "written_at": "2026-10-31T10:00:00.000Z",
        "text_count": len(texts),
        "texts": [
            {
                "text": text,
                "added_at": f"2026-10-1{index}T00:00:00.000Z",
                "edited_at": None,
            }
            for index, text in enumerate(texts)
        ],
    }
    path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")


@pytest.mark.asyncio
async def test_extension_input_tool_returns_new_items_once(local_server):
    from ankify import chrome_extension_files

    directory = chrome_extension_files.EXTENSION_FILES_DIRECTORY
    _write_snapshot(
        directory / "google-translate-test.json",
        [["en", "ru", "excess", "избыток"], ["ru", "en", "кошка", "cat"]],
    )
    _write_text_input(
        directory / "text-input-test.json",
        [
            "sich etwas zu Herzen nehmen",
            "Der Zug hat Verspätung,\nweil der Lokführer krank ist.",
        ],
    )

    async with Client(local_server) as client:
        tools = await client.list_tools()
        first = await client.call_tool("get_new_input_from_Chrome_extension", {})
        second = await client.call_tool("get_new_input_from_Chrome_extension", {})

    extension_input_tool = next(
        tool for tool in tools if tool.name == "get_new_input_from_Chrome_extension"
    )
    assert "read_vocabulary_builder_skill" in extension_input_tool.description
    assert first.data.splitlines() == [
        "Google Translate saved phrases: 2 in 1 snapshot file, 2 of them new, "
        "listed below oldest first.",
        "",
        "| Source language | Target language | Source text | Target text |",
        "|---|---|---|---|",
        "| English | Russian | excess | избыток |",
        "| Russian | English | кошка | cat |",
        "",
        "Texts added in the Chrome extension: 2 in 1 file, 2 of them new, "
        "listed below oldest first.",
        "",
        "1. sich etwas zu Herzen nehmen",
        "2. Der Zug hat Verspätung,",
        "   weil der Lokführer krank ist.",
    ]
    assert second.data.splitlines() == [
        "Google Translate saved phrases: 2 in 1 snapshot file, none of them new.",
        "",
        "Texts added in the Chrome extension: 2 in 1 file, none of them new.",
    ]


@pytest.mark.asyncio
async def test_extension_input_tool_works_with_one_source_only(local_server):
    from ankify import chrome_extension_files

    _write_text_input(
        chrome_extension_files.EXTENSION_FILES_DIRECTORY / "text-input-test.json",
        ["Schadenfreude"],
    )

    async with Client(local_server) as client:
        result = await client.call_tool("get_new_input_from_Chrome_extension", {})

    assert result.data.splitlines() == [
        "Google Translate saved phrases: none.",
        "",
        "Texts added in the Chrome extension: 1 in 1 file, 1 of them new, "
        "listed below oldest first.",
        "",
        "1. Schadenfreude",
    ]


@pytest.mark.asyncio
async def test_extension_input_tool_reports_missing_files_without_error(
    local_server,
):
    async with Client(local_server) as client:
        result = await client.call_tool("get_new_input_from_Chrome_extension", {})

    assert result.data.splitlines() == [
        "Google Translate saved phrases: none.",
        "",
        "Texts added in the Chrome extension: none.",
    ]


@pytest.mark.asyncio
async def test_extension_input_tool_fails_on_a_broken_file(local_server):
    from ankify import chrome_extension_files

    path = chrome_extension_files.EXTENSION_FILES_DIRECTORY / "text-input-broken.json"
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")

    async with Client(local_server) as client:
        with pytest.raises(ToolError, match="text-input-broken.json"):
            await client.call_tool("get_new_input_from_Chrome_extension", {})


@pytest.mark.asyncio
async def test_import_tool_imports_the_deck_file_given_as_uri_or_path(
    local_server, monkeypatch, tmp_path
):
    from ankify import anki_desktop

    received: list[Path] = []

    def fake_deliver_deck(deck: Path) -> anki_desktop.DeliveryResult:
        received.append(deck)
        return anki_desktop.DeliveryResult(
            imported=True, synced=True, message="Imported into Anki. Synced to AnkiWeb."
        )

    monkeypatch.setattr(anki_desktop, "is_available", lambda: True)
    monkeypatch.setattr(anki_desktop, "deliver_deck", fake_deliver_deck)
    deck = tmp_path / "deck.apkg"
    deck.write_bytes(b"deck")

    async with Client(local_server) as client:
        by_uri = await client.call_tool(
            "import_deck_into_Anki_desktop", {"deck_file": deck.resolve().as_uri()}
        )
        by_path = await client.call_tool(
            "import_deck_into_Anki_desktop", {"deck_file": str(deck)}
        )

    assert by_uri.data == "Imported into Anki. Synced to AnkiWeb."
    assert by_path.data == "Imported into Anki. Synced to AnkiWeb."
    assert [path.resolve() for path in received] == [deck.resolve(), deck.resolve()]


@pytest.mark.asyncio
async def test_import_tool_rejects_missing_and_wrong_files(
    local_server, monkeypatch, tmp_path
):
    from ankify import anki_desktop

    monkeypatch.setattr(anki_desktop, "is_available", lambda: True)
    text_file = tmp_path / "notes.txt"
    text_file.write_text("not a deck", encoding="utf-8")

    async with Client(local_server) as client:
        with pytest.raises(ToolError, match="not found"):
            await client.call_tool(
                "import_deck_into_Anki_desktop",
                {"deck_file": str(tmp_path / "missing.apkg")},
            )
        with pytest.raises(ToolError, match="Not an Anki deck file"):
            await client.call_tool(
                "import_deck_into_Anki_desktop", {"deck_file": str(text_file)}
            )


@pytest.mark.asyncio
async def test_import_tool_explains_when_anki_is_not_available(
    local_server, monkeypatch, tmp_path
):
    from ankify import anki_desktop

    monkeypatch.setattr(anki_desktop, "is_available", lambda: False)
    deck = tmp_path / "deck.apkg"
    deck.write_bytes(b"deck")

    async with Client(local_server) as client:
        with pytest.raises(ToolError, match="not available on this computer"):
            await client.call_tool(
                "import_deck_into_Anki_desktop", {"deck_file": str(deck)}
            )
