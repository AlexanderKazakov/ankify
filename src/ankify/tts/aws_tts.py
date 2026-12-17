import asyncio
from contextlib import closing

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..logging import get_logger
from ..settings import AWSProviderAccess, TTSVoiceOptions
from .tts_base import TTSClient
from .tts_text_preprocessor import (
    has_vocabulary_separators,
    replace_separators_with_ssml_breaks,
)


class AWSPollyClient(TTSClient):
    ssml_mapping = [
        ("/", "<break time='100ms'/>"),
        (";", "<break time='200ms'/>"),
    ]

    @staticmethod
    def possibly_preprocess_text_into_ssml(text: str) -> dict:
        """
        Semicolons are replaced with strong breaks, slashes are replaced with medium breaks.
        Everything else is left as is, since it works fine as plain text.
        If there are no characters that need to be replaced, the text is returned as is.
        If there are characters that need to be replaced, the text is returned as SSML, XML-escaped.
        """
        if not has_vocabulary_separators(text):
            return {
                "Text": text,
            }

        return {
            "Text": (
                "<speak>"
                f"{replace_separators_with_ssml_breaks(text, AWSPollyClient.ssml_mapping)}"
                "</speak>"
            ),
            "TextType": "ssml",
        }

    def __init__(self, access_settings: AWSProviderAccess, max_connections: int):
        self.logger = get_logger("ankify.tts.aws")
        session = boto3.Session(
            aws_access_key_id=access_settings.access_key_id.get_secret_value(),
            aws_secret_access_key=access_settings.secret_access_key.get_secret_value(),
            region_name=access_settings.region,
        )
        # A boto3 client can be used from several threads at the same time.
        self._client: BaseClient = session.client(
            "polly", config=Config(max_pool_connections=max_connections)
        )

    def price_category(self, voice: TTSVoiceOptions) -> str | None:
        return voice.engine

    async def aclose(self) -> None:
        self._client.close()

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(),
        retry=retry_if_exception_type((BotoCoreError, ClientError)),
    )
    async def synthesize(self, text: str, voice: TTSVoiceOptions) -> bytes:
        # boto3 blocks the thread while it waits for the network.
        return await asyncio.to_thread(self._synthesize_blocking, text, voice)

    def _synthesize_blocking(self, text: str, voice: TTSVoiceOptions) -> bytes:
        response = self._client.synthesize_speech(
            **self.possibly_preprocess_text_into_ssml(text),
            OutputFormat="mp3",
            VoiceId=voice.voice_id,
            Engine=voice.engine,
        )
        if response.get("AudioStream") is None:
            raise RuntimeError("Polly response did not contain AudioStream")

        with closing(response["AudioStream"]) as stream:
            return stream.read()
