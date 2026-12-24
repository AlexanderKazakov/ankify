import threading
from abc import ABC, abstractmethod
from time import monotonic
from typing import TYPE_CHECKING

from ..settings import TTSVoiceOptions

if TYPE_CHECKING:
    from .tts_cost_tracker import TTSCostTracker


class TextsWithoutAudioError(Exception):
    """
    Some texts have no audio. The client went on with the other texts.
    The audio of the other texts is in the dictionary passed to `synthesize`.
    """

    def __init__(self, failures: dict[str, Exception]) -> None:
        self.failures = failures
        last_text, last_error = list(failures.items())[-1]
        super().__init__(
            f"No audio for {len(failures)} text(s). "
            f"The last one is '{last_text}': {last_error}"
        )


class TimeWithoutAudio:
    """
    Measures how long the TTS requests of one deck have brought no audio.

    All Edge TTS clients of one deck share one object. They use it from several
    threads at the same time, because the TTS requests of a deck run in parallel.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._start_of_seconds_in_a_row: float | None = None
        self._seconds_in_total = 0.0

    def request_starts(self) -> float:
        """Returns the start time of the request, for `request_failed`."""
        now = monotonic()
        with self._lock:
            if self._start_of_seconds_in_a_row is None:
                self._start_of_seconds_in_a_row = now
        return now

    def request_failed(self, started_at: float) -> None:
        seconds = monotonic() - started_at
        with self._lock:
            self._seconds_in_total += seconds

    def audio_arrived(self) -> None:
        now = monotonic()
        with self._lock:
            self._start_of_seconds_in_a_row = now

    def seconds_in_a_row(self) -> float:
        """The time since the last audio, or since the first TTS request of the deck."""
        with self._lock:
            start = self._start_of_seconds_in_a_row
        if start is None:
            return 0.0
        return monotonic() - start

    def seconds_in_total(self) -> float:
        """
        The time that all failed TTS requests of the deck took together. Requests
        that fail at the same time count each with their own time.
        """
        with self._lock:
            return self._seconds_in_total


class TTSSingleLanguageClient(ABC):
    """The interface of the Edge TTS client. `EdgeTTSAdapter` connects it."""

    @abstractmethod
    def synthesize(
        self,
        entities: dict[str, bytes | None],
        language: str,
        cost_tracker: "TTSCostTracker | None" = None,
    ) -> None:
        """
        Text-to-Speech synthesis for a single fixed language and settings.
        For each item, the audio (binary) is synthesized and stored in the dictionary.

        A client may raise TextsWithoutAudioError at the end, when only some texts
        failed. Any other exception means that the whole synthesis failed.
        """
        raise NotImplementedError


class TTSClient(ABC):
    """One TTS provider.

    One object serves all languages and all TTS requests that run in parallel.
    `TTSManager` limits how many of them run at the same time.
    """

    @abstractmethod
    async def synthesize(self, text: str, voice: TTSVoiceOptions) -> bytes:
        """Return the MP3 audio of `text`. Raise an exception when there is none.

        TextsWithoutAudioError means that the deck is built without the audio of
        this text. Any other exception fails the whole deck.
        """
        raise NotImplementedError

    def for_one_deck(self) -> "TTSClient":
        """Return the client that `TTSManager` uses for the TTS requests of one deck.

        It is this object, unless the provider keeps a state per deck.
        """
        return self

    @abstractmethod
    def price_category(self, voice: TTSVoiceOptions) -> str | None:
        """The engine name that the cost tracker of this provider has a price for."""
        raise NotImplementedError

    def billable_characters(self, text: str) -> int:
        """How many characters the provider bills for `text`, or slightly more."""
        return len(text)

    async def aclose(self) -> None:
        """Close the open connections. A client without connections does nothing."""
