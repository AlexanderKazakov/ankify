from abc import ABC, abstractmethod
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
