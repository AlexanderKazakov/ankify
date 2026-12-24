import asyncio

from ..settings import TTSVoiceOptions
from .edge_tts import EdgeTTSSingleLanguageClient
from .tts_base import TimeWithoutAudio, TTSClient


class EdgeTTSAdapter(TTSClient):
    """Lets `TTSManager` use the Edge TTS client.

    The Edge TTS client has one object per voice, and its call blocks the thread.
    It counts the texts that failed in a row and the time without audio, and it
    stops the requests after too many of them. So every deck gets its own adapter
    with its own Edge TTS clients.
    """

    def __init__(self) -> None:
        self._client_of_voice: dict[str, EdgeTTSSingleLanguageClient] = {}
        # All voices of the deck share it.
        self._time_without_audio = TimeWithoutAudio()

    def for_one_deck(self) -> "EdgeTTSAdapter":
        return EdgeTTSAdapter()

    def price_category(self, voice: TTSVoiceOptions) -> str:
        return "free"

    async def synthesize(self, text: str, voice: TTSVoiceOptions) -> bytes:
        """Raises TextsWithoutAudioError when Edge TTS gave no audio for `text`."""
        if voice.voice_id not in self._client_of_voice:
            self._client_of_voice[voice.voice_id] = EdgeTTSSingleLanguageClient(
                voice, self._time_without_audio
            )
        client = self._client_of_voice[voice.voice_id]
        audio_of_text: dict[str, bytes | None] = {text: None}
        # The language is only for the cost tracker, and TTSManager does that itself.
        await asyncio.to_thread(client.synthesize, audio_of_text, language="")
        return audio_of_text[text]
