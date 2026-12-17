"""A TTS provider without network, for tests of the code around the TTS requests."""

import asyncio

import pytest

from ankify.settings import ProviderAccessSettings, Text2SpeechSettings, TTSVoiceOptions
from ankify.tts import tts_manager as tts_manager_module
from ankify.tts.tts_base import TextsWithoutAudioError, TTSClient
from ankify.tts.tts_manager import TTSManager


class FakeTTSClient(TTSClient):
    """Returns the text itself as audio. Fails for the texts in `failing_texts`.

    For the texts in `silent_texts` it gives no audio the way Edge TTS does: the deck
    is built without the audio of these texts.
    """

    def __init__(
        self,
        seconds_per_request: float = 0,
        failing_texts: frozenset[str] = frozenset(),
        silent_texts: frozenset[str] = frozenset(),
    ) -> None:
        self.seconds_per_request = seconds_per_request
        self.failing_texts = failing_texts
        self.silent_texts = silent_texts
        self.requested: list[tuple[str, str]] = []
        self.finished: list[str] = []
        self.open_requests = 0
        self.most_open_requests = 0
        self.closed = False

    def price_category(self, voice: TTSVoiceOptions) -> str:
        return "neural"

    async def synthesize(self, text: str, voice: TTSVoiceOptions) -> bytes:
        self.requested.append((voice.voice_id, text))
        self.open_requests += 1
        self.most_open_requests = max(self.most_open_requests, self.open_requests)
        try:
            if text in self.failing_texts:
                raise RuntimeError("the fake TTS provider has no audio")
            if text in self.silent_texts:
                raise TextsWithoutAudioError({text: ConnectionError("dropped")})
            await asyncio.sleep(self.seconds_per_request)
        finally:
            self.open_requests -= 1
        self.finished.append(text)
        return text.encode("utf-8")

    async def aclose(self) -> None:
        self.closed = True


def use_fake_tts_client(monkeypatch: pytest.MonkeyPatch, client: FakeTTSClient) -> None:
    """Every TTSManager created after this call sends its requests to `client`."""
    monkeypatch.setattr(
        tts_manager_module, "create_tts_client", lambda *arguments: client
    )


def tts_manager_with(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeTTSClient,
    max_parallel_requests: int | None = None,
) -> TTSManager:
    use_fake_tts_client(monkeypatch, client)
    return TTSManager(
        Text2SpeechSettings(
            default_provider="azure", max_parallel_requests=max_parallel_requests
        ),
        ProviderAccessSettings(),
    )
