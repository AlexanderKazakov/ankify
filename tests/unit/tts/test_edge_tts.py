"""Tests of the Edge TTS client with a fake service that drops requests."""

import asyncio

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
from ankify.tts import tts_base
from ankify.tts.edge_tts import EdgeTTSSingleLanguageClient
from ankify.tts.tts_base import TextsWithoutAudioError, TimeWithoutAudio
from ankify.tts.tts_cost_tracker import EdgeTTSCostTracker
from ankify.tts.tts_manager import NoAudioError, TTSManager
from ankify.vocab_entry import VocabEntry


class FakeEdgeService:
    """Replaces `edge_tts.Communicate`.

    `errors` has a list of errors per text. Each request for the text raises the next
    one after a part of the audio. When the list is empty, the request succeeds.

    `seconds` is the clock of `TimeWithoutAudio`. A failed request moves it forward
    by `seconds_per_failed_request`.
    """

    def __init__(self) -> None:
        self.errors: dict[str, list[Exception]] = {}
        self.requests: list[tuple[str, int]] = []
        self.receive_timeouts: set[int] = set()
        self.seconds = 0.0
        self.seconds_per_failed_request = 0.0

    def communicate(
        self, text: str, voice: str, *, max_retries: int, receive_timeout: int
    ):
        self.requests.append((text, max_retries))
        self.receive_timeouts.add(receive_timeout)
        return _FakeCommunicate(text, self.errors.get(text, []), self)

    def request_failed(self) -> None:
        self.seconds += self.seconds_per_failed_request

    @property
    def requested_texts(self) -> list[str]:
        return [text for text, _ in self.requests]


class _FakeCommunicate:
    def __init__(
        self, text: str, errors: list[Exception], service: FakeEdgeService
    ) -> None:
        self._text = text
        self._errors = errors
        self._service = service

    async def stream(self):
        yield {"type": "audio", "data": b"audio of "}
        if self._errors:
            self._service.request_failed()
            raise self._errors.pop(0)
        yield {"type": "SentenceBoundary"}
        yield {"type": "audio", "data": self._text.encode("utf-8")}


@pytest.fixture
def service(monkeypatch) -> FakeEdgeService:
    fake = FakeEdgeService()
    monkeypatch.setattr(edge_tts, "Communicate", fake.communicate)
    monkeypatch.setattr(tenacity.nap.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(tts_base, "monotonic", lambda: fake.seconds)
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


def _timeouts(texts: list[str]) -> dict[str, list[Exception]]:
    return {text: [asyncio.TimeoutError()] for text in texts}


def test_the_client_waits_15_seconds_for_data(service, client):
    client.synthesize({"itching": None}, "english")

    assert service.receive_timeouts == {15}


@pytest.mark.parametrize(
    "timeout", [asyncio.TimeoutError(), aiohttp.ServerTimeoutError("no data")]
)
def test_a_request_is_not_repeated_after_a_timeout(service, client, timeout):
    service.errors["itching"] = [timeout]
    entities = {"itching": None, "selfish": None}

    with pytest.raises(TextsWithoutAudioError) as raised:
        client.synthesize(entities, "english")

    assert service.requested_texts == ["itching", "selfish"]
    assert list(raised.value.failures) == ["itching"]
    assert entities["selfish"] == b"audio of selfish"


def test_texts_are_not_requested_after_30_seconds_without_audio(service, client):
    service.seconds_per_failed_request = 15
    service.errors = _timeouts(["a", "b", "c", "d"])
    entities = dict.fromkeys(["a", "b", "c", "d"])

    with pytest.raises(TextsWithoutAudioError, match="'d': not requested.*30 seconds"):
        client.synthesize(entities, "english")

    assert service.requested_texts == ["a", "b"]
    assert set(entities.values()) == {None}


def test_the_time_without_audio_starts_again_with_every_audio(service, client):
    service.seconds_per_failed_request = 15
    service.errors = _timeouts(["a", "b", "c", "d"])
    entities = dict.fromkeys(["a", "works", "b", "c", "d"])

    with pytest.raises(TextsWithoutAudioError) as raised:
        client.synthesize(entities, "english")

    assert service.requested_texts == ["a", "works", "b", "c"]
    assert list(raised.value.failures) == ["a", "b", "c", "d"]


def test_texts_are_not_requested_after_60_seconds_of_failed_requests(service, client):
    service.seconds_per_failed_request = 15
    service.errors = _timeouts(["a", "b", "c", "d", "e"])
    texts = ["a", "works 1", "b", "works 2", "c", "works 3", "d", "works 4", "e"]
    entities = dict.fromkeys(texts)

    with pytest.raises(TextsWithoutAudioError, match="'e': not requested.*60 seconds"):
        client.synthesize(entities, "english")

    assert service.requested_texts == texts[:7]
    assert entities["works 3"] == b"audio of works 3"
    assert entities["works 4"] is None


def test_no_language_is_requested_after_60_seconds_of_failed_requests(service):
    service.seconds_per_failed_request = 15
    service.errors = _timeouts(["a", "b", "c", "d"])
    english, german = _clients_of_one_deck()
    english_texts = ["a", "works 1", "b", "works 2", "c", "works 3", "d"]

    with pytest.raises(TextsWithoutAudioError):
        english.synthesize(dict.fromkeys(english_texts), "english")
    with pytest.raises(TextsWithoutAudioError, match="60 seconds") as raised:
        german.synthesize(dict.fromkeys(["x", "y"]), "german")

    assert service.requested_texts == english_texts
    assert list(raised.value.failures) == ["x", "y"]


def test_a_request_is_not_repeated_after_30_seconds_without_audio(service, client):
    service.seconds_per_failed_request = 20
    service.errors["itching"] = [aiohttp.ClientError("no network") for _ in range(3)]

    with pytest.raises(TextsWithoutAudioError):
        client.synthesize({"itching": None}, "english")

    assert service.requested_texts == ["itching", "itching"]


def _clients_of_one_deck() -> tuple[
    EdgeTTSSingleLanguageClient, EdgeTTSSingleLanguageClient
]:
    time_without_audio = TimeWithoutAudio()
    return (
        EdgeTTSSingleLanguageClient(
            TTSVoiceOptions(voice_id="en-US-AndrewNeural"), time_without_audio
        ),
        EdgeTTSSingleLanguageClient(
            TTSVoiceOptions(voice_id="de-DE-KillianNeural"), time_without_audio
        ),
    )


def test_the_other_language_of_the_deck_gets_one_request_with_one_attempt(service):
    service.seconds_per_failed_request = 15
    service.errors = _timeouts(["a", "b", "c"])
    service.errors["x"] = [ConnectionClosedBeforeAudio("dropped")]
    english, german = _clients_of_one_deck()

    with pytest.raises(TextsWithoutAudioError):
        english.synthesize(dict.fromkeys(["a", "b", "c"]), "english")
    with pytest.raises(TextsWithoutAudioError) as raised:
        german.synthesize(dict.fromkeys(["x", "y"]), "german")

    assert service.requested_texts == ["a", "b", "x"]
    assert dict(service.requests)["x"] == 0
    assert list(raised.value.failures) == ["x", "y"]


def test_a_working_language_is_not_stopped_by_the_other_language(service):
    service.seconds_per_failed_request = 15
    service.errors = _timeouts(["a", "b", "c"])
    english, german = _clients_of_one_deck()
    german_entities = dict.fromkeys(["x", "y"])

    with pytest.raises(TextsWithoutAudioError):
        english.synthesize(dict.fromkeys(["a", "b", "c"]), "english")
    german.synthesize(german_entities, "german")

    assert german_entities == {"x": b"audio of x", "y": b"audio of y"}
    retries = dict(service.requests)
    assert retries["x"] == 0
    # The audio of x started the time without audio again.
    assert retries["y"] > 0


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


async def test_manager_measures_the_time_without_audio_over_all_voices_of_one_deck(
    service, tmp_path
):
    service.seconds_per_failed_request = 15
    fronts = [f"text {number}" for number in range(6)]
    service.errors = _timeouts(fronts)
    entries = _notes_with_english_fronts(fronts)
    manager = _manager(max_parallel_requests=1)

    await manager.synthesize(entries, tmp_path)

    # The fourth failed English text makes 60 seconds of failed requests. Then the
    # German voice gets no request either, although all its texts had audio.
    assert service.requested_texts == [
        "text 0",
        "Wort 0",
        "text 1",
        "Wort 1",
        "text 2",
        "Wort 2",
        "text 3",
    ]
    assert all(entry.front_audio is None for entry in entries)
    assert [entry.back_audio is not None for entry in entries] == [True] * 3 + [
        False
    ] * 3

    # The next deck starts with a new time.
    next_entries = _notes_with_english_fronts(["after"])
    await manager.synthesize(next_entries, tmp_path)

    assert next_entries[0].front_audio.read_bytes() == b"audio of after"


async def test_manager_stops_parallel_requests_after_30_seconds_without_audio(
    service, tmp_path
):
    service.seconds_per_failed_request = 15
    entries = _notes_with_english_fronts([f"text {number}" for number in range(40)])
    texts = [text for entry in entries for text in (entry.front, entry.back)]
    service.errors = _timeouts(texts)

    with pytest.raises(NoAudioError, match="no audio at all"):
        await _manager(max_parallel_requests=8).synthesize(entries, tmp_path)

    # 8 requests are open at the start. Every failed request frees the place for
    # one more, until four failed requests have taken 60 seconds together.
    # Without the time limits, 10 texts per voice are requested.
    assert len(service.requested_texts) <= 8 + 3
