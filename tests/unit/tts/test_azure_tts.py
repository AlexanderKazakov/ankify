import asyncio
from xml.etree import ElementTree

import httpx
import pytest

from ankify.settings import AzureProviderAccess, TTSVoiceOptions
from ankify.tts.azure_tts import AzureTTSClient, AzureTTSError

GERMAN_VOICE = TTSVoiceOptions(voice_id="de-DE-KillianNeural")
SSML = "{http://www.w3.org/2001/10/synthesis}"


@pytest.fixture(autouse=True)
def no_waits_between_attempts(monkeypatch):
    async def no_sleep(seconds: float) -> None:
        pass

    monkeypatch.setattr(AzureTTSClient.synthesize.retry, "sleep", no_sleep)


def _synthesize(answers: list[httpx.Response | Exception], text: str = "Haus"):
    """Runs one synthesis. Azure gives the answers in their order."""
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        next_answer = answers[len(requests) - 1]
        if isinstance(next_answer, Exception):
            raise next_answer
        return next_answer

    async def run() -> bytes:
        client = AzureTTSClient(
            AzureProviderAccess(subscription_key="test-key", region="northeurope"),
            transport=httpx.MockTransport(answer),
        )
        try:
            return await client.synthesize(text, GERMAN_VOICE)
        finally:
            await client.aclose()

    try:
        result: bytes | Exception = asyncio.run(run())
    except Exception as e:
        result = e
    return result, requests


def test_request_follows_the_azure_rest_api():
    audio, requests = _synthesize([httpx.Response(200, content=b"mp3")])

    assert audio == b"mp3"
    [request] = requests
    assert request.method == "POST"
    assert (
        str(request.url)
        == "https://northeurope.tts.speech.microsoft.com/cognitiveservices/v1"
    )
    assert request.headers["Ocp-Apim-Subscription-Key"] == "test-key"
    assert request.headers["Content-Type"] == "application/ssml+xml"
    assert (
        request.headers["X-Microsoft-OutputFormat"] == "audio-16khz-32kbitrate-mono-mp3"
    )
    assert request.headers["User-Agent"] == "Ankify"


def test_body_is_valid_ssml_with_escaped_text_and_pauses():
    _, requests = _synthesize(
        [httpx.Response(200, content=b"mp3")], text='R&D <b> "da"/dort; Größe'
    )

    speak = ElementTree.fromstring(requests[0].content.decode("utf-8"))
    voice = speak.find(f"{SSML}voice")
    assert speak.tag == f"{SSML}speak"
    assert speak.get("{http://www.w3.org/XML/1998/namespace}lang") == "de-DE"
    assert voice.get("name") == "de-DE-KillianNeural"
    assert "".join(voice.itertext()) == 'R&D <b> "da"dort Größe'
    assert [pause.get("time") for pause in voice.findall(f"{SSML}break")] == [
        "200ms",
        "300ms",
    ]


@pytest.mark.parametrize(
    "temporary_error",
    [
        httpx.Response(429),
        httpx.Response(503),
        httpx.ConnectError("no connection"),
        httpx.ReadTimeout("too slow"),
    ],
    ids=["429", "503", "no-connection", "timeout"],
)
def test_temporary_error_is_followed_by_a_new_attempt(temporary_error):
    audio, requests = _synthesize(
        [temporary_error, httpx.Response(200, content=b"mp3")]
    )

    assert audio == b"mp3"
    assert len(requests) == 2


def test_gives_up_after_six_attempts():
    error, requests = _synthesize([httpx.Response(429)] * 10)

    assert isinstance(error, AzureTTSError)
    assert "429" in str(error)
    assert len(requests) == 6


@pytest.mark.parametrize("status", [400, 401, 415])
def test_error_that_stays_is_not_repeated(status):
    error, requests = _synthesize([httpx.Response(status)] * 10)

    assert isinstance(error, AzureTTSError)
    assert str(status) in str(error)
    assert len(requests) == 1


def test_answer_without_audio_is_an_error():
    error, requests = _synthesize([httpx.Response(200, content=b"")])

    assert isinstance(error, AzureTTSError)
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("text", "characters"),
    [
        ("Haus, groß", 10),
        # A pause is a tag with 21 characters in the place of the slash.
        ("da/dort", 6 + 21),
        ("你好", 4),
        ("猫です", 4),
        ("안녕", 2),
    ],
)
def test_billable_characters_follow_the_azure_rules(text, characters):
    client = AzureTTSClient(AzureProviderAccess(subscription_key="test-key"))

    assert client.billable_characters(text) == characters
