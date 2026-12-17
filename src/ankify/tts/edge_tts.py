import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Awaitable, Callable, TYPE_CHECKING

import aiohttp
import edge_tts
from edge_tts.exceptions import EdgeTTSException, IncompleteAudio, WebSocketError
from tenacity import (
    Retrying,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from ..logging import get_logger
from ..settings import TTSVoiceOptions
from .tts_base import TextsWithoutAudioError, TTSSingleLanguageClient
from .tts_text_preprocessor import replace_separators_with_plain_text

if TYPE_CHECKING:
    from .tts_cost_tracker import TTSCostTracker


# Edge TTS often accepts a request and then closes the connection without any audio.
# The edge-tts library repeats such a request this many times, after waits of
# 1, 2 and 4 seconds.
_RETRIES_OF_DROPPED_REQUEST = 3

# The edge-tts library does not repeat a request after these errors, so we do it.
_ERRORS_TO_RETRY = (
    aiohttp.ClientError,
    asyncio.TimeoutError,
    IncompleteAudio,
    WebSocketError,
)

# The service or the network failed. The text gets no audio, the next text may work.
_SERVICE_ERRORS = (EdgeTTSException, aiohttp.ClientError, asyncio.TimeoutError)

# After this many failed texts in a row, every next text gets only one attempt, until
# one succeeds. After more failed texts in a row, the next texts are not requested.
# So the user does not wait for many minutes when the service is down.
_FAILED_TEXTS_BEFORE_SINGLE_ATTEMPTS = 3
_FAILED_TEXTS_BEFORE_GIVING_UP = 10


class EdgeTTSSingleLanguageClient(TTSSingleLanguageClient):
    @staticmethod
    def possibly_preprocess_text(text: str) -> str:
        """
        Edge TTS does not support SSML, so we replace slashes with punctuation.
        """
        return replace_separators_with_plain_text(text)

    def __init__(self, language_settings: TTSVoiceOptions) -> None:
        self.logger = get_logger("ankify.tts.edge")
        self.logger.debug(
            "Initializing Edge TTS client for voice id '%s'", language_settings.voice_id
        )
        self._language_settings = language_settings
        # The failed texts in a row are counted over all calls of `synthesize`.
        # `EdgeTTSAdapter` calls it once per text, from several threads at the same
        # time, with one object per voice and deck.
        self._failed_texts_lock = threading.Lock()
        self._failed_in_a_row = 0
        self._last_error: Exception | None = None

    def synthesize(
        self,
        entities: dict[str, bytes | None],
        language: str,
        cost_tracker: "TTSCostTracker | None" = None,
    ) -> None:
        self.logger.info(
            "Synthesizing speech for %d entities, voice id '%s'",
            len(entities),
            self._language_settings.voice_id,
        )

        failures: dict[str, Exception] = {}
        for text in entities:
            with self._failed_texts_lock:
                failed_in_a_row = self._failed_in_a_row
                last_error = self._last_error
            if failed_in_a_row >= _FAILED_TEXTS_BEFORE_GIVING_UP:
                failures[text] = last_error
                continue
            try:
                entities[text] = self._synthesize_single(
                    text,
                    retry=failed_in_a_row < _FAILED_TEXTS_BEFORE_SINGLE_ATTEMPTS,
                )
            except _SERVICE_ERRORS as e:
                self.logger.error(
                    "Edge TTS gave no audio. voice_id='%s' text='%s' error=%s: %s",
                    self._language_settings.voice_id,
                    text,
                    type(e).__name__,
                    e,
                )
                failures[text] = e
                with self._failed_texts_lock:
                    self._last_error = e
                    self._failed_in_a_row += 1
                continue
            with self._failed_texts_lock:
                self._failed_in_a_row = 0
            if cost_tracker:
                cost_tracker.track_usage(text, "free", language)

        if failures:
            raise TextsWithoutAudioError(failures)

    def _run_coroutine(self, coro_factory: Callable[[], Awaitable[bytes]]) -> bytes:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro_factory())

        self.logger.debug("Running Edge TTS coroutine in a dedicated event loop thread")

        def runner() -> bytes:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                return loop.run_until_complete(coro_factory())
            finally:
                loop.close()
                asyncio.set_event_loop(None)

        with ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(runner).result()

    def _synthesize_single(self, text: str, retry: bool = True) -> bytes:
        prepared_text = self.possibly_preprocess_text(text)
        max_retries = _RETRIES_OF_DROPPED_REQUEST if retry else 0
        retrying = Retrying(
            reraise=True,
            stop=stop_after_attempt(3 if retry else 1),
            wait=wait_exponential(),
            retry=retry_if_exception_type(_ERRORS_TO_RETRY),
        )
        return retrying(
            self._run_coroutine,
            lambda: self._synthesize_single_async(prepared_text, max_retries),
        )

    async def _synthesize_single_async(self, text: str, max_retries: int) -> bytes:
        self.logger.debug(
            "Calling Edge TTS: voice=%s text=%s", self._language_settings.voice_id, text
        )
        communicate = edge_tts.Communicate(
            text, self._language_settings.voice_id, max_retries=max_retries
        )
        audio_chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_chunks.append(chunk["data"])

        if not audio_chunks:
            self.logger.error(
                "Edge TTS returned no audio. voice_id='%s' text='%s'",
                self._language_settings.voice_id,
                text,
            )
            raise RuntimeError("Edge TTS response did not contain audio data")

        return b"".join(audio_chunks)
