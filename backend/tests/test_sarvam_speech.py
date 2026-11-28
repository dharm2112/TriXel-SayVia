import asyncio
import base64

import httpx
import pytest
from pydantic import SecretStr

from app.api.routes.voice import get_speech_provider
from app.config import get_settings
from app.main import app
from app.schemas import AssistantLanguage
from app.services.rate_limit import voice_rate_limiter
from app.services.speech import (
    SarvamSpeechAdapter,
    SpeechCreditsExhaustedError,
    SpeechProviderError,
    SpeechRateLimitedError,
    SpeechServiceNotConfigured,
)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    voice_rate_limiter.reset()


def _sarvam_settings(*, codec: str = "wav"):
    return get_settings().model_copy(
        update={
            "speech_provider": "sarvam",
            "sarvam_api_key": SecretStr("sarvam-test-secret"),
            "sarvam_base_url": "https://api.sarvam.ai",
            "sarvam_tts_output_codec": codec,
        }
    )


def test_get_speech_provider_selects_sarvam_when_configured() -> None:
    provider = get_speech_provider(_sarvam_settings())
    assert isinstance(provider, SarvamSpeechAdapter)


def test_sarvam_requires_configuration() -> None:
    settings = get_settings().model_copy(
        update={"speech_provider": "sarvam", "sarvam_api_key": None}
    )
    adapter = SarvamSpeechAdapter(settings)
    with pytest.raises(SpeechServiceNotConfigured):
        asyncio.run(adapter.transcribe(b"RIFF", AssistantLanguage.GUJARATI))
    with pytest.raises(SpeechServiceNotConfigured):
        asyncio.run(adapter.synthesize("Hello", AssistantLanguage.ENGLISH_INDIA))


@pytest.mark.parametrize(
    ("language", "expected_transcript"),
    [
        (AssistantLanguage.GUJARATI, "હોસ્પિટલનો સમય શું છે?"),
        (AssistantLanguage.HINDI, "अस्पताल का समय क्या है?"),
        (AssistantLanguage.ENGLISH_INDIA, "What are the opening hours?"),
    ],
)
def test_sarvam_stt_uses_selected_locale_and_header(
    language: AssistantLanguage,
    expected_transcript: str,
) -> None:
    captured: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers["api-subscription-key"]
        captured["body"] = request.read().decode("latin-1")
        return httpx.Response(200, json={"transcript": f"  {expected_transcript}  "})

    async def run() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            adapter = SarvamSpeechAdapter(_sarvam_settings(), client)
            return await adapter.transcribe(b"RIFF-wav-bytes", language)

    transcript = asyncio.run(run())
    assert transcript == expected_transcript
    assert str(captured["url"]) == "https://api.sarvam.ai/speech-to-text"
    assert captured["key"] == "sarvam-test-secret"
    assert language.value in str(captured["body"])
    assert "saaras:v4" in str(captured["body"])


def test_sarvam_tts_decodes_base64_wav_and_mp3() -> None:
    raw_wav = b"RIFF\x00\x00\x00\x00WAVEfmt "
    encoded = base64.b64encode(raw_wav).decode("ascii")
    captured: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers["api-subscription-key"]
        captured["body"] = request.read().decode("utf-8")
        return httpx.Response(200, json={"audios": [encoded]})

    async def run() -> bytes:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            adapter = SarvamSpeechAdapter(_sarvam_settings(codec="wav"), client)
            assert adapter.synthesis_media_type == "audio/wav"
            return await adapter.synthesize("નમસ્કાર", AssistantLanguage.GUJARATI)

    audio = asyncio.run(run())
    assert audio == raw_wav
    assert str(captured["url"]) == "https://api.sarvam.ai/text-to-speech"
    assert captured["key"] == "sarvam-test-secret"
    assert "bulbul:v4-flash" in str(captured["body"])
    assert "gu-IN" in str(captured["body"])


@pytest.mark.parametrize(
    ("status_code", "expected_exc"),
    [
        (402, SpeechCreditsExhaustedError),
        (429, SpeechRateLimitedError),
        (403, SpeechProviderError),
        (503, SpeechProviderError),
    ],
)
def test_sarvam_error_mapping_hides_vendor_body(
    status_code: int,
    expected_exc: type[Exception],
) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text="vendor secret internal trace")

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
            adapter = SarvamSpeechAdapter(_sarvam_settings(), client)
            await adapter.transcribe(b"RIFF", AssistantLanguage.HINDI)

    with pytest.raises(expected_exc) as exc_info:
        asyncio.run(run())
    assert "vendor secret" not in str(exc_info.value)


def test_sarvam_invalid_base64_and_json_fail_safely() -> None:
    def bad_tts(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"audios": ["not-valid-base64!!!"]})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(bad_tts)) as client:
            adapter = SarvamSpeechAdapter(_sarvam_settings(), client)
            await adapter.synthesize("Hello", AssistantLanguage.ENGLISH_INDIA)

    with pytest.raises(SpeechProviderError):
        asyncio.run(run())


def test_voice_routes_return_truthful_media_type_and_sanitized_402_429(client) -> None:
    class MockSarvamWavProvider:
        synthesis_media_type = "audio/wav"

        async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str:
            raise SpeechCreditsExhaustedError("exhausted")

        async def synthesize(self, text: str, language: AssistantLanguage) -> bytes:
            return b"RIFF-wav"

    app.dependency_overrides[get_speech_provider] = lambda: MockSarvamWavProvider()
    try:
        stt_resp = client.post(
            "/api/v1/voice/transcribe?language=en-IN",
            content=b"RIFF",
            headers={"Content-Type": "audio/wav"},
        )
        assert stt_resp.status_code == 402
        assert stt_resp.json()["detail"]["code"] == "VOICE_CREDITS_EXHAUSTED"

        tts_resp = client.post(
            "/api/v1/voice/synthesize",
            json={"text": "Hello", "language": "en-IN"},
        )
        assert tts_resp.status_code == 200
        assert tts_resp.headers["content-type"] == "audio/wav"
        assert tts_resp.headers["cache-control"] == "no-store"
        assert tts_resp.content == b"RIFF-wav"
    finally:
        app.dependency_overrides.clear()
