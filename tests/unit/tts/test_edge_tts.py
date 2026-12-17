"""Tests of the Edge TTS client with a fake service that drops requests."""

import aiohttp
import edge_tts
import pytest
import tenacity
from edge_tts.exceptions import (
    ConnectionClosedBeforeAudio,
    IncompleteAudio,
    NoAudioReceived,
)

from ankify.settings import ProviderAccessSettings, Text2SpeechSettings, TTSVoiceOptions
from ankify.tts.edge_tts import EdgeTTSSingleLanguageClient
from ankify.tts.tts_base import TextsWithoutAudioError
from ankify.tts.tts_cost_tracker import EdgeTTSCostTracker
from ankify.tts.tts_manager import NoAudioError, TTSManager
from ankify.vocab_entry import VocabEntry


class FakeEdgeService:
    """Replaces `edge_tts.Communicate`.

    `errors` has a list of errors per text. Each request for the text raises the next
    one after a part of the audio. When the list is empty, the request succeeds.
    """

    def __init__(self) -> None:
        self.errors: dict[str, list[Exception]] = {}
        self.requests: list[tuple[str, int]] = []

    def communicate(self, text: str, voice: str, *, max_retries: int):
        self.requests.append((text, max_retries))
        return _FakeCommunicate(text, self.errors.get(text, []))

    @property
    def requested_texts(self) -> list[str]:
        return [text for text, _ in self.requests]


class _FakeCommunicate:
    def __init__(self, text: str, errors: list[Exception]) -> None:
        self._text = text
        self._errors = errors

    async def stream(self):
        yield {"type": "audio", "data": b"audio of "}
        if self._errors:
            raise self._errors.pop(0)
        yield {"type": "SentenceBoundary"}
        yield {"type": "audio", "data": self._text.encode("utf-8")}


@pytest.fixture
def service(monkeypatch) -> FakeEdgeService:
    fake = FakeEdgeService()
    monkeypatch.setattr(edge_tts, "Communicate", fake.communicate)
    monkeypatch.setattr(tenacity.nap.time, "sleep", lambda seconds: None)
    return fake


@pytest.fixture
def client() -> EdgeTTSSingleLanguageClient:
    return EdgeTTSSingleLanguageClient(TTSVoiceOptions(voice_id="en-US-AndrewNeural"))


def test_every_text_gets_its_audio(service, client):
    entities = {"itching": None, "selfish": None}

    client.synthesize(entities, "english")

    assert entities == {
        "itching": b"audio of itching",
        "selfish": b"audio of selfish",
    }
    # The edge-tts library repeats the dropped requests, when it is told to.
    assert all(max_retries > 0 for _, max_retries in service.requests)


def test_a_dropped_text_does_not_stop_the_other_texts(service, client):
    dropped = ConnectionClosedBeforeAudio("dropped", close_code=1006)
    service.errors["itching"] = [dropped]
    entities = {"nothing": None, "itching": None, "selfish": None}
    tracker = EdgeTTSCostTracker()

    with pytest.raises(TextsWithoutAudioError, match="itching") as raised:
        client.synthesize(entities, "english", tracker)

    assert raised.value.failures == {"itching": dropped}
    assert entities == {
        "nothing": b"audio of nothing",
        "itching": None,
        "selfish": b"audio of selfish",
    }
    assert sum(usage.chars for usage in tracker._usage.values()) == len(
        "nothing" + "selfish"
    )


@pytest.mark.parametrize(
    "error", [IncompleteAudio("cut off"), aiohttp.ClientError("no network")]
)
def test_a_request_is_repeated_and_the_cut_off_audio_is_not_used(
    service, client, error
):
    service.errors["itching"] = [error]
    entities = {"itching": None}

    client.synthesize(entities, "english")

    assert entities == {"itching": b"audio of itching"}
    assert service.requested_texts == ["itching", "itching"]


def test_texts_get_one_attempt_while_the_service_is_down(service, client):
    def network_errors() -> list[Exception]:
        return [aiohttp.ClientError("no network") for _ in range(3)]

    service.errors = {
        "a": network_errors(),
        "b": network_errors(),
        "c": network_errors(),
        "d": network_errors(),
    }
    entities = dict.fromkeys(["a", "b", "c", "d", "works", "after"])

    with pytest.raises(TextsWithoutAudioError) as raised:
        client.synthesize(entities, "english")

    assert list(raised.value.failures) == ["a", "b", "c", "d"]
    assert "".join(service.requested_texts) == "aaabbbcccd" + "works" + "after"
    retries = dict(service.requests)
    assert retries["c"] > 0
    assert retries["d"] == retries["works"] == 0
    # One success is enough to trust the service again.
    assert retries["after"] > 0


def test_the_client_gives_up_after_many_failed_texts_in_a_row(service, client):
    texts = [f"text {number}" for number in range(30)]
    service.errors = {text: [ConnectionClosedBeforeAudio("dropped")] for text in texts}
    entities = dict.fromkeys(texts)

    with pytest.raises(TextsWithoutAudioError, match="30 text.*dropped") as raised:
        client.synthesize(entities, "english")

    assert service.requested_texts == texts[:10]
    assert list(raised.value.failures) == texts
    assert set(entities.values()) == {None}


def test_a_text_that_the_voice_cannot_speak_is_a_failure_of_this_text(service, client):
    service.errors["..."] = [NoAudioReceived("finished without any audio")]
    entities = {"...": None, "selfish": None}

    with pytest.raises(TextsWithoutAudioError) as raised:
        client.synthesize(entities, "english")

    assert list(raised.value.failures) == ["..."]
    assert entities["selfish"] == b"audio of selfish"


def test_an_error_in_the_configuration_is_not_hidden(service, client):
    service.errors["itching"] = [ValueError("Invalid voice")]

    with pytest.raises(ValueError, match="Invalid voice"):
        client.synthesize({"itching": None}, "english")


# The tests below run Edge TTS the way the servers do: `TTSManager` sends one call
# per text through `EdgeTTSAdapter`, and several calls run at the same time.


def _manager(max_parallel_requests: int) -> TTSManager:
    return TTSManager(
        Text2SpeechSettings(
            default_provider="edge", max_parallel_requests=max_parallel_requests
        ),
        ProviderAccessSettings(),
    )


def _notes_with_english_fronts(fronts: list[str]) -> list[VocabEntry]:
    return [
        VocabEntry(front, f"Wort {number}", "English", "German")
        for number, front in enumerate(fronts)
    ]


async def test_manager_keeps_the_deck_when_one_text_is_dropped(service, tmp_path):
    service.errors["itching"] = [ConnectionClosedBeforeAudio("dropped")]
    entries = _notes_with_english_fronts(["itching", "selfish"])

    await _manager(max_parallel_requests=8).synthesize(entries, tmp_path)

    assert entries[0].front_audio is None
    assert entries[0].back_audio.read_bytes() == b"audio of Wort 0"
    assert entries[1].front_audio.read_bytes() == b"audio of selfish"
    assert entries[1].back_audio.read_bytes() == b"audio of Wort 1"


async def test_manager_counts_the_failed_texts_of_one_voice_over_all_calls(
    service, tmp_path
):
    fronts = [f"text {number}" for number in range(30)]
    service.errors = {
        front: [ConnectionClosedBeforeAudio("dropped")] for front in fronts
    }
    entries = _notes_with_english_fronts(fronts)
    manager = _manager(max_parallel_requests=1)

    await manager.synthesize(entries, tmp_path)

    requested_fronts = [text for text in service.requested_texts if text in fronts]
    assert requested_fronts == fronts[:10]
    retries = dict(service.requests)
    assert retries["text 2"] > 0
    assert retries["text 3"] == 0
    assert all(entry.front_audio is None for entry in entries)
    # The German voice has its own count, so every German text has audio.
    assert all(entry.back_audio is not None for entry in entries)

    # The next deck starts with a new count.
    next_entries = _notes_with_english_fronts(["after"])
    await manager.synthesize(next_entries, tmp_path)

    assert next_entries[0].front_audio.read_bytes() == b"audio of after"
    assert retries["text 2"] == dict(service.requests)["after"]


async def test_manager_stops_the_requests_also_when_they_run_in_parallel(
    service, tmp_path
):
    fronts = [f"text {number}" for number in range(60)]
    service.errors = {
        front: [ConnectionClosedBeforeAudio("dropped")] for front in fronts
    }
    entries = _notes_with_english_fronts(fronts)

    await _manager(max_parallel_requests=8).synthesize(entries, tmp_path)

    requested_fronts = [text for text in service.requested_texts if text in fronts]
    # 10 failed texts, and at most 7 more requests that were already open.
    assert 10 <= len(requested_fronts) <= 17
    assert all(entry.front_audio is None for entry in entries)
    assert all(entry.back_audio is not None for entry in entries)


async def test_manager_fails_the_deck_when_edge_tts_gives_no_audio_at_all(
    service, tmp_path
):
    entries = _notes_with_english_fronts(["itching", "selfish"])
    service.errors = {
        text: [ConnectionClosedBeforeAudio("dropped")]
        for entry in entries
        for text in (entry.front, entry.back)
    }

    with pytest.raises(NoAudioError, match="no audio at all.*dropped"):
        await _manager(max_parallel_requests=8).synthesize(entries, tmp_path)
