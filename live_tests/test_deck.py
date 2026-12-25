"""An AI client reads the skill and makes a deck with real speech from Azure."""

import re

from .accounts import OWNER
from .decks import convert, is_mp3, read_deck


async def test_ai_client_reads_the_skill_and_a_reference_file(mcp_client_of):
    async with mcp_client_of(OWNER) as client:
        skill = await client.call_tool("read_vocabulary_builder_skill", {})
        reference = await client.call_tool(
            "read_vocabulary_builder_skill",
            {"reference_files": ["references/note-type-basic.md"]},
        )

    skill_text = skill.content[0].text
    reference_text = reference.content[0].text
    assert "# Anki Vocabulary Builder" in skill_text
    assert "convert_TSV_to_Anki_deck" in skill_text
    assert "references/note-type-basic.md" in reference_text
    assert "# Anki Vocabulary Builder" not in reference_text


async def test_deck_with_real_speech_downloads_and_opens(
    real_speech, live_server, mcp_client_of
):
    tsv = "the dog\tder Hund\tEnglish\tGerman\nthe cat\tdie Katze\tEnglish\tGerman"

    async with mcp_client_of(OWNER) as client:
        link = await convert(client, tsv, deck_name="Live test: Tiere")

    assert re.fullmatch(
        re.escape(live_server.url) + r"/decks/Live_test_Tiere-[0-9a-f-]{36}\.apkg",
        link,
    )
    # The app user opens the link in a browser, without the sign-in of the AI client.
    async with live_server.http_client() as http:
        download = await http.get(link)
    assert download.status_code == 200
    assert "attachment" in download.headers["Content-Disposition"]
    # The link works without sign-in, so no log may contain it.
    assert link.rsplit("/", 1)[1] not in live_server.log_text_of_all_programs()

    deck = read_deck(download.content)
    assert len(deck.notes) == 2
    texts_of_notes = [" ".join(fields) for fields in deck.notes]
    assert "the dog" in texts_of_notes[0] and "der Hund" in texts_of_notes[0]
    assert "the cat" in texts_of_notes[1] and "die Katze" in texts_of_notes[1]
    # One audio file for each of the 4 note sides, and every note side plays its file.
    assert len(deck.audio) == 4
    assert len(set(deck.audio.values())) == 4, "Two note sides have the same audio"
    for name, audio in deck.audio.items():
        assert is_mp3(audio), name
        # Half a second of speech is larger than this.
        assert len(audio) > 2_000, name
        assert sum(f"[sound:{name}]" in texts for texts in texts_of_notes) == 1
