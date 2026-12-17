import asyncio

import pytest

from ankify.tts.tts_manager import NoAudioError
from ankify.vocab_entry import VocabEntry

from .fake_tts import FakeTTSClient, tts_manager_with


def _entries(count: int, word: str = "word") -> list[VocabEntry]:
    return [
        VocabEntry(f"{word} {i}", f"Wort {word} {i}", "English", "German")
        for i in range(count)
    ]


async def test_every_note_side_gets_its_own_audio(monkeypatch, tmp_path):
    client = FakeTTSClient()
    entries = _entries(3)

    await tts_manager_with(monkeypatch, client).synthesize(entries, tmp_path)

    for entry in entries:
        assert entry.front_audio.read_bytes().decode("utf-8") == entry.front
        assert entry.back_audio.read_bytes().decode("utf-8") == entry.back
    assert len(list(tmp_path.iterdir())) == 6


async def test_same_text_in_the_same_language_is_requested_once(monkeypatch, tmp_path):
    client = FakeTTSClient()
    entries = [
        VocabEntry("Hand", "Hand", "English", "German"),
        VocabEntry("Hand", "Ruka", "english", "English"),
    ]

    await tts_manager_with(monkeypatch, client).synthesize(entries, tmp_path)

    assert sorted(text for _, text in client.requested) == ["Hand", "Hand", "Ruka"]
    assert entries[0].front_audio == entries[1].front_audio
    # The German word with the same letters has its own audio.
    assert entries[0].front_audio != entries[0].back_audio


async def test_two_decks_share_one_limit_of_parallel_requests(monkeypatch, tmp_path):
    client = FakeTTSClient(seconds_per_request=0.005)
    manager = tts_manager_with(monkeypatch, client, max_parallel_requests=4)

    await asyncio.gather(
        manager.synthesize(_entries(10, "one"), tmp_path),
        manager.synthesize(_entries(10, "two"), tmp_path),
    )

    assert client.most_open_requests == 4
    assert len(client.requested) == 40


async def test_failed_text_is_named_and_stops_the_other_requests(monkeypatch, tmp_path):
    client = FakeTTSClient(
        seconds_per_request=0.01, failing_texts=frozenset({"word 0"})
    )
    manager = tts_manager_with(monkeypatch, client, max_parallel_requests=2)

    with pytest.raises(RuntimeError, match="english text 'word 0'.*no audio"):
        await manager.synthesize(_entries(50), tmp_path)

    assert client.open_requests == 0
    assert len(client.requested) < 10
    # The limit has its free places back, so the next deck works.
    await manager.synthesize(_entries(2, "next"), tmp_path)


def _two_notes() -> list[VocabEntry]:
    return [
        VocabEntry("der Juckreiz", "itching", "German", "English"),
        VocabEntry("egoistisch", "selfish", "German", "English"),
    ]


async def test_only_the_silent_text_has_no_audio(monkeypatch, tmp_path):
    client = FakeTTSClient(silent_texts=frozenset({"itching"}))
    entries = _two_notes()

    await tts_manager_with(monkeypatch, client).synthesize(entries, tmp_path)

    assert entries[0].front_audio.read_bytes() == b"der Juckreiz"
    assert entries[0].back_audio is None
    assert entries[1].front_audio.read_bytes() == b"egoistisch"
    assert entries[1].back_audio.read_bytes() == b"selfish"
    # A silent text does not stop the other requests.
    assert len(client.requested) == 4


async def test_one_silent_language_does_not_stop_the_other_language(
    monkeypatch, tmp_path
):
    client = FakeTTSClient(silent_texts=frozenset({"der Juckreiz", "egoistisch"}))
    entries = _two_notes()

    await tts_manager_with(monkeypatch, client).synthesize(entries, tmp_path)

    assert [entry.front_audio for entry in entries] == [None, None]
    assert entries[0].back_audio.read_bytes() == b"itching"
    assert entries[1].back_audio.read_bytes() == b"selfish"


async def test_no_audio_at_all_is_an_error_with_the_reason(monkeypatch, tmp_path):
    client = FakeTTSClient(
        silent_texts=frozenset({"der Juckreiz", "itching", "egoistisch", "selfish"})
    )

    with pytest.raises(NoAudioError, match="no audio at all.*'selfish': dropped"):
        await tts_manager_with(monkeypatch, client).synthesize(_two_notes(), tmp_path)

    assert list(tmp_path.iterdir()) == []


async def test_empty_vocabulary_is_not_an_error(monkeypatch, tmp_path):
    await tts_manager_with(monkeypatch, FakeTTSClient()).synthesize([], tmp_path)


async def test_unknown_language_fails_before_the_first_request(monkeypatch, tmp_path):
    client = FakeTTSClient()
    entries = [*_entries(3), VocabEntry("a", "b", "English", "Klingon")]

    with pytest.raises(ValueError, match="klingon"):
        await tts_manager_with(monkeypatch, client).synthesize(entries, tmp_path)

    assert client.requested == []


async def test_close_closes_the_clients(monkeypatch, tmp_path):
    client = FakeTTSClient()
    manager = tts_manager_with(monkeypatch, client)
    await manager.synthesize(_entries(1), tmp_path)

    await manager.aclose()

    assert client.closed


async def test_billable_characters_count_each_requested_text_once(monkeypatch):
    manager = tts_manager_with(monkeypatch, FakeTTSClient())
    entries = [
        VocabEntry("cat", "Katze", "English", "German"),
        VocabEntry("cat", "Kater", "English", "German"),
    ]

    assert manager.billable_characters(entries) == len("cat" + "Katze" + "Kater")

    with pytest.raises(ValueError, match="klingon"):
        manager.billable_characters([VocabEntry("a", "b", "English", "Klingon")])
