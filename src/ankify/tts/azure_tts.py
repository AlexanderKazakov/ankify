from xml.sax.saxutils import quoteattr

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from ..logging import get_logger
from ..settings import AzureProviderAccess, TTSVoiceOptions
from .tts_base import TTSClient
from .tts_text_preprocessor import (
    count_chinese_characters,
    lang_code_from_voice_id,
    replace_separators_with_ssml_breaks,
)

# Too many requests, and errors on the side of Azure. A later attempt can pass.
_TEMPORARY_ERROR_STATUS_CODES = {429, 500, 502, 503, 504}


class AzureTTSError(RuntimeError):
    """Azure answered a TTS request without audio. A new attempt cannot help."""


class AzureTTSTemporaryError(AzureTTSError):
    """Azure is busy or has a problem. A new attempt can pass."""


class AzureTTSClient(TTSClient):
    """Azure Speech text-to-speech over the Azure REST API.

    https://learn.microsoft.com/azure/ai-services/speech-service/rest-text-to-speech
    """

    ssml_mapping = [
        ("/", "<break time='200ms'/>"),
        (";", "<break time='300ms'/>"),
    ]

    @staticmethod
    def text_to_ssml(text: str, voice_id: str) -> str:
        """The REST API accepts only SSML.

        Slashes become medium pauses and semicolons become longer pauses.
        """
        content = AzureTTSClient._ssml_content(text)
        return (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            f"xml:lang={quoteattr(lang_code_from_voice_id(voice_id))}>"
            f"<voice name={quoteattr(voice_id)}>{content}</voice></speak>"
        )

    @staticmethod
    def _ssml_content(text: str) -> str:
        return replace_separators_with_ssml_breaks(text, AzureTTSClient.ssml_mapping)

    def __init__(
        self,
        access_settings: AzureProviderAccess,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        """`transport` replaces the network in tests."""
        self.logger = get_logger("ankify.tts.azure")
        self._http = httpx.AsyncClient(
            base_url=f"https://{access_settings.region}.tts.speech.microsoft.com",
            headers={
                "Ocp-Apim-Subscription-Key": (
                    access_settings.subscription_key.get_secret_value()
                ),
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "audio-16khz-32kbitrate-mono-mp3",
                "User-Agent": "Ankify",
            },
            timeout=httpx.Timeout(30, connect=10),
            transport=transport,
        )

    def price_category(self, voice: TTSVoiceOptions) -> str:
        return "neural"

    def billable_characters(self, text: str) -> int:
        """Azure bills the tags for pauses, and every Chinese character twice.

        https://learn.microsoft.com/azure/ai-services/speech-service/text-to-speech#billable-characters
        """
        return len(self._ssml_content(text)) + count_chinese_characters(text)

    async def aclose(self) -> None:
        await self._http.aclose()

    # 6 attempts. The waits are about 1, 2, 4, 8 and 16 seconds plus up to 1 random
    # second, so that parallel requests do not all start again in the same moment.
    @retry(
        reraise=True,
        stop=stop_after_attempt(6),
        wait=wait_exponential_jitter(initial=1, max=20, jitter=1),
        retry=retry_if_exception_type((AzureTTSTemporaryError, httpx.TransportError)),
    )
    async def synthesize(self, text: str, voice: TTSVoiceOptions) -> bytes:
        response = await self._http.post(
            "/cognitiveservices/v1",
            content=self.text_to_ssml(text, voice.voice_id).encode("utf-8"),
        )
        if response.status_code in _TEMPORARY_ERROR_STATUS_CODES:
            self.logger.warning(
                "Azure TTS answered with status %d, voice '%s'",
                response.status_code,
                voice.voice_id,
            )
            raise AzureTTSTemporaryError(
                f"Azure TTS answered with status {response.status_code}"
            )
        if response.status_code != 200:
            raise AzureTTSError(
                f"Azure TTS answered with status {response.status_code} "
                f"{response.reason_phrase}"
            )
        if not response.content:
            raise AzureTTSError("Azure TTS returned no audio")
        return response.content
