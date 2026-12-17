from abc import ABC, abstractmethod
from time import monotonic
from typing import TYPE_CHECKING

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

    All clients of one deck share one object.
    """

    def __init__(self) -> None:
        self._start_of_seconds_in_a_row: float | None = None
        self._seconds_in_total = 0.0

    def new_deck(self) -> None:
        self._start_of_seconds_in_a_row = None
        self._seconds_in_total = 0.0

    def request_starts(self) -> float:
        """Returns the start time of the request, for `request_failed`."""
        now = monotonic()
        if self._start_of_seconds_in_a_row is None:
            self._start_of_seconds_in_a_row = now
        return now

    def request_failed(self, started_at: float) -> None:
        self._seconds_in_total += monotonic() - started_at

    def audio_arrived(self) -> None:
        self._start_of_seconds_in_a_row = monotonic()

    def seconds_in_a_row(self) -> float:
        """The time since the last audio, or since the first TTS request of the deck."""
        if self._start_of_seconds_in_a_row is None:
            return 0.0
        return monotonic() - self._start_of_seconds_in_a_row

    def seconds_in_total(self) -> float:
        """The time that all failed TTS requests of the deck took together."""
        return self._seconds_in_total


class TTSSingleLanguageClient(ABC):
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
