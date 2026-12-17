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

from ankify.settings import TTSVoiceOptions
from ankify.tts import tts_base
from ankify.tts.edge_tts import EdgeTTSSingleLanguageClient
from ankify.tts.tts_base import TextsWithoutAudioError, TimeWithoutAudio
from ankify.tts.tts_cost_tracker import EdgeTTSCostTracker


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
