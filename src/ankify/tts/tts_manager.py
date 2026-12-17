import asyncio
import uuid
from pathlib import Path

from ..logging import get_logger
from ..settings import (
    LanguageTTSConfig,
    ProviderAccessSettings,
    Text2SpeechSettings,
    TTSProvider,
)
from ..vocab_entry import VocabEntry
from .default_tts_configuration import DefaultTTSConfigurator
from .tts_base import TextsWithoutAudioError, TTSClient
from .tts_cost_tracker import MultiProviderCostTracker

# How many TTS requests run at the same time when the settings do not say it.
# Measured on 2026-12-17 with these values, on a home internet connection:
# - Azure, free tier F0: 200 requests in 16 seconds. 24 of them got status 429 and
#   passed in a later attempt. Microsoft documents only 20 requests per 60 seconds for
#   F0, so this can be slower on another day. The paid tier allows 30 per second.
# - Edge TTS: 100 requests in 30 seconds.
# - AWS Polly: 40 requests in 5 seconds.
DEFAULT_MAX_PARALLEL_REQUESTS: dict[TTSProvider, int] = {
    "azure": 8,
    "aws": 8,
    "edge": 8,
}


def create_tts_client(
    provider: TTSProvider,
    access: ProviderAccessSettings,
    max_parallel_requests: int,
) -> TTSClient:
    """
    TTS provider modules are imported lazily to allow installations
    with only a subset of TTS dependencies.
    """
    if provider == "aws":
        try:
            from .aws_tts import AWSPollyClient
        except ImportError as e:
            raise ImportError(
                "AWS TTS provider requires 'boto3'. "
                "Install ankify with the 'tts-aws' extra"
            ) from e
        return AWSPollyClient(access.aws, max_connections=max_parallel_requests)
    if provider == "azure":
        # httpx is always installed, because FastMCP needs it.
        from .azure_tts import AzureTTSClient

        return AzureTTSClient(access.azure)
    if provider == "edge":
        try:
            from .edge_tts_adapter import EdgeTTSAdapter
        except ImportError as e:
            raise ImportError(
                "Edge TTS provider requires 'edge-tts'. "
                "Install ankify with the 'tts-edge' extra"
            ) from e
        return EdgeTTSAdapter()
    raise ValueError(f"Unsupported TTS provider: {provider}")


class NoAudioError(RuntimeError):
    """The TTS provider gave no audio, and the deck cannot be built without it."""


class TTSManager:
    """Runs the TTS requests of all decks.

    The server creates one object at start and uses it until it stops. The object owns
    the connections to the TTS providers and the limit of parallel TTS requests.
    """

    def __init__(
        self,
        tts_settings: Text2SpeechSettings,
        provider_settings: ProviderAccessSettings,
    ) -> None:
        self.logger = get_logger("ankify.tts.manager")
        self._provider_settings = provider_settings
        self._configured_languages = {
            language.lower(): config
            for language, config in (tts_settings.languages or {}).items()
        }
        self._defaults_configurator = DefaultTTSConfigurator(
            default_provider=tts_settings.default_provider
        )
        self._max_parallel_requests = (
            tts_settings.max_parallel_requests
            or DEFAULT_MAX_PARALLEL_REQUESTS[tts_settings.default_provider]
        )
        self._free_request_slots = asyncio.Semaphore(self._max_parallel_requests)
        self._clients: dict[TTSProvider, TTSClient] = {}

    async def aclose(self) -> None:
        """Close the connections to the TTS providers."""
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()

    def voice_config(self, language: str) -> LanguageTTSConfig:
        """Raises ValueError for a language without a voice."""
        configured = self._configured_languages.get(language.lower())
        return configured or self._defaults_configurator.get_config(language)

    def _voices(
        self, entries: list[VocabEntry]
    ) -> dict[tuple[str, str], LanguageTTSConfig]:
        """One TTS request for each different pair of language and text.

        Raises ValueError for a language without a voice.
        """
        return {
            (language.lower(), text): self.voice_config(language)
            for entry in entries
            for language, text in (
                (entry.front_language, entry.front),
                (entry.back_language, entry.back),
            )
        }

    def billable_characters(self, entries: list[VocabEntry]) -> int:
        """How many characters the TTS providers bill for this deck.

        Raises ValueError for a language without a voice.
        """
        return sum(
            self._client(voice.provider).billable_characters(text)
            for (_, text), voice in self._voices(entries).items()
        )

    async def synthesize(self, entries: list[VocabEntry], audio_dir: Path) -> None:
        """Write the audio files to `audio_dir` and their paths into `entries`.

        When Edge TTS gives no audio for some texts, the audio paths of these texts
        stay None. Raises NoAudioError when Azure or AWS Polly gives no audio for one
        text, and when no text of the deck has audio.
        """
        # All languages are checked here, before the first TTS request.
        voices = self._voices(entries)
        self.logger.info(
            "Starting TTS for %d vocabulary entries, %d TTS requests",
            len(entries),
            len(voices),
        )
        clients = {
            provider: self._client(provider).for_one_deck()
            for provider in {voice.provider for voice in voices.values()}
        }
        texts_without_audio: list[TextsWithoutAudioError] = []
        cost_tracker = MultiProviderCostTracker()
        try:
            async with asyncio.TaskGroup() as task_group:
                tasks = {
                    (language, text): task_group.create_task(
                        self._write_audio_file(
                            text,
                            language,
                            voice,
                            clients[voice.provider],
                            audio_dir,
                            cost_tracker,
                            texts_without_audio,
                        )
                    )
                    for (language, text), voice in voices.items()
                }
        except ExceptionGroup as errors:
            # The task group stops all other TTS requests after the first error.
            raise errors.exceptions[0] from None
        finally:
            cost_tracker.log_summary()

        if tasks and len(texts_without_audio) == len(tasks):
            raise NoAudioError(
                f"The TTS service gave no audio at all. {texts_without_audio[-1]}"
            ) from texts_without_audio[-1]

        for entry in entries:
            entry.front_audio = tasks[
                entry.front_language.lower(), entry.front
            ].result()
            entry.back_audio = tasks[entry.back_language.lower(), entry.back].result()

    async def _write_audio_file(
        self,
        text: str,
        language: str,
        voice: LanguageTTSConfig,
        client: TTSClient,
        audio_dir: Path,
        cost_tracker: MultiProviderCostTracker,
        texts_without_audio: list[TextsWithoutAudioError],
    ) -> Path | None:
        """Returns None when the deck is built without the audio of this text."""
        async with self._free_request_slots:
            try:
                audio = await client.synthesize(text, voice.options)
            except TextsWithoutAudioError as e:
                texts_without_audio.append(e)
                return None
            except Exception as e:
                raise NoAudioError(
                    f"No audio for the {language} text '{text}': {e}"
                ) from e
        cost_tracker.get_tracker(voice.provider).track_usage(
            text, client.price_category(voice.options), language
        )
        path = audio_dir / f"ankify-{uuid.uuid4()}.mp3"
        path.write_bytes(audio)
        return path

    def _client(self, provider: TTSProvider) -> TTSClient:
        if provider not in self._clients:
            self._clients[provider] = create_tts_client(
                provider, self._provider_settings, self._max_parallel_requests
            )
        return self._clients[provider]
