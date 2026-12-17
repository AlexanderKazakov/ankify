"""Tests of TTSManager with fake clients of the TTS providers."""

import pytest

from ankify.settings import ProviderAccessSettings, Text2SpeechSettings
from ankify.tts import tts_base, tts_manager
from ankify.tts.tts_base import TextsWithoutAudioError
from ankify.vocab_entry import VocabEntry


class FakeClient:
    def __init__(self, silent_texts: set[str], error: Exception | None) -> None:
        self._silent_texts = silent_texts
        self._error = error

    def synthesize(self, entities, language, cost_tracker=None) -> None:
        if self._error is not None:
            raise self._error
        failures = {}
        for text in entities:
            if text in self._silent_texts:
                failures[text] = ConnectionError("dropped")
            else:
                entities[text] = text.encode("utf-8")
        if failures:
            raise TextsWithoutAudioError(failures)


@pytest.fixture
def synthesize(monkeypatch, tmp_path):
    def run(entries, silent_texts=frozenset(), error=None) -> None:
        monkeypatch.setattr(
            tts_manager,
            "create_tts_single_language_client",
            lambda config, providers, time_without_audio: (
                FakeClient(set(silent_texts), error),
                "edge",
            ),
        )
        manager = tts_manager.TTSManager(
            Text2SpeechSettings(default_provider="edge"), ProviderAccessSettings()
        )
        manager.synthesize(entries, tmp_path)

    return run


def _entries() -> list[VocabEntry]:
    return [
        VocabEntry("der Juckreiz", "itching", "German", "English"),
        VocabEntry("egoistisch", "selfish", "German", "English"),
    ]


def test_all_entries_get_audio_files(synthesize):
    entries = _entries()

    synthesize(entries)

    assert entries[0].front_audio.read_bytes() == b"der Juckreiz"
    assert entries[0].back_audio.read_bytes() == b"itching"
    assert entries[1].back_audio.read_bytes() == b"selfish"


def test_only_the_failed_text_has_no_audio(synthesize):
    entries = _entries()

    synthesize(entries, silent_texts={"itching"})

    assert entries[0].front_audio.read_bytes() == b"der Juckreiz"
    assert entries[0].back_audio is None
    assert entries[1].front_audio.read_bytes() == b"egoistisch"
    assert entries[1].back_audio.read_bytes() == b"selfish"


def test_one_silent_language_does_not_stop_the_other_language(synthesize):
    entries = _entries()

    synthesize(entries, silent_texts={"der Juckreiz", "egoistisch"})

    assert [entry.front_audio for entry in entries] == [None, None]
    assert entries[0].back_audio.read_bytes() == b"itching"


def test_no_audio_at_all_is_an_error_with_the_reason(synthesize):
    silent_texts = {"der Juckreiz", "itching", "egoistisch", "selfish"}

    with pytest.raises(RuntimeError, match="no audio at all.*'selfish': dropped"):
        synthesize(_entries(), silent_texts=silent_texts)


def test_other_errors_of_a_provider_stop_the_synthesis(synthesize):
    with pytest.raises(RuntimeError, match="Azure TTS synthesis failed"):
        synthesize(_entries(), error=RuntimeError("Azure TTS synthesis failed: 401"))


def test_empty_vocabulary_is_not_an_error(synthesize):
    synthesize([])


def test_all_languages_of_a_deck_share_one_time_without_audio(monkeypatch, tmp_path):
    seconds = 0.0
    monkeypatch.setattr(tts_base, "monotonic", lambda: seconds)
    received = []

    def create_client(config, providers, time_without_audio):
        received.append(time_without_audio)
        return FakeClient(set(), None), "edge"

    monkeypatch.setattr(tts_manager, "create_tts_single_language_client", create_client)
    manager = tts_manager.TTSManager(
        Text2SpeechSettings(default_provider="edge"), ProviderAccessSettings()
    )

    manager.synthesize(_entries(), tmp_path)

    german, english = received
    assert german is english

    # The time of the first deck does not count for the next deck.
    request_started_at = german.request_starts()
    seconds = 100.0
    german.request_failed(request_started_at)
    assert german.seconds_in_a_row() == 100.0
    assert german.seconds_in_total() == 100.0

    manager.synthesize(_entries(), tmp_path)

    assert german.seconds_in_a_row() == 0.0
    assert german.seconds_in_total() == 0.0
