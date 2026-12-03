import subprocess
import tempfile
import threading
import wave
from functools import cache
from pathlib import Path
from platform import system

import azure.cognitiveservices.speech as speechsdk
import pytest

from ankify.settings import AzureProviderAccess

from .live_api_retries import call_with_retries

# Azure reports a failed session after about 14 seconds (measured on 2026-12-03).
# A shorter wait misses the error and returns an empty text instead.
_SESSION_END_TIMEOUT_S = 30

_PCM_SAMPLES_PER_SECOND = 16000


class AzureSpeechToTextError(RuntimeError):
    """Azure speech-to-text returned an error, returned no text or did not finish."""


def _runs_on_macos() -> bool:
    return system() == "Darwin"


@cache
def _azure_speech_mp3_support_error() -> str | None:
    speech_config = speechsdk.SpeechConfig(
        subscription="dummy",
        region="westeurope",
    )
    compressed_format = speechsdk.audio.AudioStreamFormat(
        compressed_stream_format=speechsdk.audio.AudioStreamContainerFormat.MP3
    )
    stream = speechsdk.audio.PushAudioInputStream(compressed_format)
    stream.close()
    audio_config = speechsdk.audio.AudioConfig(stream=stream)

    try:
        # Recognizer construction loads the native MP3 codec pipeline before
        # any Azure network request, so dummy credentials are enough here.
        speechsdk.SpeechRecognizer(
            speech_config=speech_config,
            audio_config=audio_config,
        )
    except RuntimeError as exc:
        message = str(exc)
        if "SPXERR_GSTREAMER_NOT_FOUND_ERROR" in message or "0x29" in message:
            return message
        raise

    return None


def _mp3_to_pcm_on_macos(audio_bytes: bytes) -> bytes:
    """Convert MP3 to 16 kHz, 16 bit, mono PCM with `afconvert`, a part of macOS."""
    with tempfile.TemporaryDirectory() as directory:
        mp3_path = Path(directory) / "audio.mp3"
        wav_path = Path(directory) / "audio.wav"
        mp3_path.write_bytes(audio_bytes)
        subprocess.run(
            [
                "afconvert",
                "-f",
                "WAVE",
                "-d",
                f"LEI16@{_PCM_SAMPLES_PER_SECOND}",
                "-c",
                "1",
                str(mp3_path),
                str(wav_path),
            ],
            check=True,
            capture_output=True,
        )
        with wave.open(str(wav_path), "rb") as wav_file:
            return wav_file.readframes(wav_file.getnframes())


def _closed_audio_stream(audio_bytes: bytes) -> speechsdk.audio.PushAudioInputStream:
    """Put the whole MP3 audio into a stream that Azure Speech SDK can read."""
    if _runs_on_macos():
        # Azure Speech SDK reads MP3 through GStreamer. It cannot load GStreamer
        # on macOS. So the SDK gets PCM audio on macOS.
        stream_format = speechsdk.audio.AudioStreamFormat(
            samples_per_second=_PCM_SAMPLES_PER_SECOND,
            bits_per_sample=16,
            channels=1,
        )
        audio_bytes = _mp3_to_pcm_on_macos(audio_bytes)
    else:
        stream_format = speechsdk.audio.AudioStreamFormat(
            compressed_stream_format=speechsdk.audio.AudioStreamContainerFormat.MP3
        )

    stream = speechsdk.audio.PushAudioInputStream(stream_format)
    stream.write(audio_bytes)
    stream.close()
    return stream


class AzureSTTHelper:
    """Thin wrapper around Azure Speech SDK for speech-to-text in tests."""

    @staticmethod
    def require_mp3_support() -> None:
        """Fail clearly when Azure Speech SDK cannot read MP3 test audio."""
        if _runs_on_macos():
            return

        support_error = _azure_speech_mp3_support_error()
        if support_error is None:
            return

        pytest.fail(
            "Azure Speech SDK cannot read MP3 audio because GStreamer is not "
            "installed or is not visible at runtime.\n\n"
            "Install GStreamer before running tests/unit/tts/test_tts_providers.py.\n\n"
            "Linux install command:\n"
            "  sudo apt-get install -y libgstreamer1.0-0 "
            "gstreamer1.0-plugins-base gstreamer1.0-plugins-good "
            "gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly\n\n"
            f"Original Azure SDK error: {support_error}",
            pytrace=False,
        )

    @staticmethod
    def transcribe(
        audio_bytes: bytes,
        language_code: str,
        azure_access: AzureProviderAccess,
    ) -> str:
        """Transcribe MP3 audio bytes via Azure speech-to-text.

        An Azure error, an empty text and a session that does not finish are
        repeated after a wait, see `live_api_retries.py`.
        """
        return call_with_retries(
            lambda: AzureSTTHelper._transcribe_once(
                audio_bytes, language_code, azure_access
            ),
            description=f"Azure speech-to-text ({language_code})",
            # Azure Speech SDK raises RuntimeError for its own errors.
            # AzureSpeechToTextError is a RuntimeError too.
            retry_on=(RuntimeError,),
        )

    @staticmethod
    def _transcribe_once(
        audio_bytes: bytes,
        language_code: str,
        azure_access: AzureProviderAccess,
    ) -> str:
        """Run one Azure continuous recognition over the whole audio.

        Uses continuous recognition instead of ``recognize_once`` so that
        pauses inside the audio (e.g. between slash-separated alternatives)
        do not cause premature truncation.
        """
        speech_config = speechsdk.SpeechConfig(
            subscription=azure_access.subscription_key.get_secret_value(),
            region=azure_access.region,
        )
        speech_config.speech_recognition_language = language_code

        audio_config = speechsdk.audio.AudioConfig(
            stream=_closed_audio_stream(audio_bytes)
        )
        recognizer = speechsdk.SpeechRecognizer(
            speech_config=speech_config,
            audio_config=audio_config,
        )

        session_ended = threading.Event()
        segments: list[str] = []
        errors: list[str] = []

        def _on_recognized(evt: speechsdk.SpeechRecognitionEventArgs) -> None:
            if evt.result.reason == speechsdk.ResultReason.RecognizedSpeech:
                segments.append(evt.result.text)

        def _on_canceled(evt: speechsdk.SpeechRecognitionCanceledEventArgs) -> None:
            cancellation = evt.result.cancellation_details
            if cancellation.reason == speechsdk.CancellationReason.Error:
                errors.append(cancellation.error_details)
            session_ended.set()

        def _on_session_stopped(evt: speechsdk.SessionEventArgs) -> None:
            session_ended.set()

        recognizer.recognized.connect(_on_recognized)
        recognizer.canceled.connect(_on_canceled)
        recognizer.session_stopped.connect(_on_session_stopped)

        recognizer.start_continuous_recognition()
        ended_in_time = session_ended.wait(timeout=_SESSION_END_TIMEOUT_S)
        recognizer.stop_continuous_recognition()
        # The free Azure pricing tier allows 1 concurrent speech-to-text request.
        # So this request should be closed before the next one starts.
        try:
            speechsdk.Connection.from_recognizer(recognizer).close()
        except RuntimeError:
            # The SDK sometimes refuses the close with the error
            # SPXERR_CHANGE_CONNECTION_STATUS_NOT_ALLOWED (1 of 90 calls in
            # GitHub Actions). The recognized text is complete at this point.
            pass

        if errors:
            raise AzureSpeechToTextError(f"Azure speech-to-text failed: {errors[0]}")
        if not ended_in_time:
            raise AzureSpeechToTextError(
                "Azure speech-to-text did not finish in "
                f"{_SESSION_END_TIMEOUT_S} seconds"
            )

        text = " ".join(segments).strip()
        if not text:
            raise AzureSpeechToTextError("Azure speech-to-text returned no text")
        return text
