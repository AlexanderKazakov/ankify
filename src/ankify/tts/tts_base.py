from abc import ABC, abstractmethod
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
