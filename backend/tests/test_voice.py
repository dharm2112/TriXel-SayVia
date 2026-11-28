import asyncio
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import Appointment, Department, Hospital
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.speech import AzureSpeechAdapter, SpeechProviderError
from app.api.routes.voice import get_speech_provider


def test_text_turn_answers_from_configured_hospital_data(client, db_session) -> None:
    seed_demo_data(db_session)

    response = client.post(
        "/api/v1/voice/respond",
        json={"text": "When are you open?", "language": "en-IN"},
    )

    assert response.status_code == 200
    assert response.json()["kind"] == "answer"
    assert response.json()["source"] == "hospital-info"
    assert "Monday-Friday, 09:00-17:00 (demo only)" in response.json()["text"]
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("Show me the departments", "en-IN", "Cardiology"),
        ("डॉक्टरों की सूची बताइए", "hi-IN", "Dr. Mira Example"),
        ("ડૉક્ટર વિશે જણાવો", "gu-IN", "Dr. Mira Example"),
    ],
)
def test_directory_intents_support_selected_languages(
    client,
    db_session,
    text: str,
    language: str,
    expected: str,
) -> None:
    seed_demo_data(db_session)

    response = client.post(
        "/api/v1/voice/respond",
        json={"text": text, "language": language},
    )

    assert response.status_code == 200
    assert expected in response.json()["text"]
    assert response.json()["language"] == language


def test_directory_intent_cannot_read_other_hospital_records(client, db_session) -> None:
    seed_demo_data(db_session)
    other_hospital_id = "77777777-7777-4777-8777-777777777777"
    db_session.add(
        Hospital(
            hospital_id=UUID(other_hospital_id),
            name="Other Fictional Hospital",
            address="Not for this request",
            phone="+91-00000-00001",
            opening_hours="Other demo hours",
            timezone="Asia/Kolkata",
        )
    )
    db_session.flush()
    db_session.add(
        Department(
            hospital_id=UUID(other_hospital_id),
            name="Secret Other Department",
            description="Must not be returned.",
        )
    )
    db_session.commit()

    response = client.post(
        "/api/v1/voice/respond",
        json={"text": "List departments", "language": "en-IN"},
    )

    assert response.status_code == 200
    assert "Secret Other Department" not in response.json()["text"]


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("I have chest pain", "en-IN"),
        ("मुझे सांस लेने में तकलीफ है", "hi-IN"),
        ("મને છાતીમાં દુખાવો છે", "gu-IN"),
    ],
)
def test_emergency_requests_show_human_escalation(client, text: str, language: str) -> None:
    response = client.post(
        "/api/v1/voice/respond",
        json={"text": text, "language": language},
    )

    assert response.status_code == 200
    assert response.json()["kind"] == "human_help"
    assert "112" in response.json()["text"]


def test_patient_and_appointment_actions_are_not_executed_by_voice(client, db_session) -> None:
    seed_demo_data(db_session)

    response = client.post(
        "/api/v1/voice/respond",
        json={"text": "Book an appointment for me", "language": "en-IN"},
    )

    assert response.status_code == 200
    assert response.json()["kind"] == "staff_assistance"
    assert "not created or changed" in response.json()["text"]
    assert db_session.scalar(select(Department).where(Department.name == "Cardiology")) is not None
    assert db_session.scalar(select(Appointment)) is None


def test_medical_questions_are_referred_to_qualified_staff(client) -> None:
    response = client.post(
        "/api/v1/voice/respond",
        json={"text": "What medicine should I take for fever?", "language": "en-IN"},
    )

    assert response.status_code == 200
    assert response.json()["kind"] == "staff_assistance"
    assert "cannot provide medical advice" in response.json()["text"]


def test_navigation_answer_uses_configured_map(client, db_session) -> None:
    seed_demo_data(db_session)

    response = client.post(
        "/api/v1/voice/respond",
        json={
            "text": "Directions to Demo Cardiology",
            "language": "en-IN",
            "session_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        },
    )

    assert response.status_code == 200
    assert response.json()["source"] == "navigation"
    assert "Demo Main Entrance" in response.json()["text"]
    assert "Demo Cardiology" in response.json()["text"]


def test_conversation_session_can_be_cleared(client) -> None:
    session_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    response = client.delete(f"/api/v1/voice/session/{session_id}")

    assert response.status_code == 204
    assert response.headers["cache-control"] == "no-store"


def test_voice_request_rejects_unknown_language_and_extra_fields(client) -> None:
    unknown_language = client.post(
        "/api/v1/voice/respond",
        json={"text": "When are you open?", "language": "fr-FR"},
    )
    extra_field = client.post(
        "/api/v1/voice/respond",
        json={"text": "When are you open?", "language": "en-IN", "hospital_id": "untrusted"},
    )

    assert unknown_language.status_code == 422
    assert extra_field.status_code == 422


def test_transcription_rejects_invalid_content_type(client) -> None:
    response = client.post(
        "/api/v1/voice/transcribe?language=en-IN",
        content=b"not audio",
        headers={"Content-Type": "text/plain"},
    )

    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"


def test_transcription_rejects_empty_and_oversized_recordings(client) -> None:
    empty = client.post(
        "/api/v1/voice/transcribe?language=en-IN",
        content=b"",
        headers={"Content-Type": "audio/wav"},
    )
    oversized = client.post(
        "/api/v1/voice/transcribe?language=en-IN",
        content=b"x" * (2 * 1024 * 1024 + 1),
        headers={"Content-Type": "audio/wav"},
    )

    assert empty.status_code == 422
    assert empty.json()["detail"]["code"] == "EMPTY_AUDIO"
    assert oversized.status_code == 413
    assert oversized.json()["detail"]["code"] == "AUDIO_TOO_LARGE"


def test_transcription_is_unavailable_without_provider_configuration(client) -> None:
    settings = get_settings().model_copy(
        update={"azure_speech_key": None, "azure_speech_endpoint": None}
    )
    app.dependency_overrides[get_speech_provider] = lambda: AzureSpeechAdapter(settings)

    response = client.post(
        "/api/v1/voice/transcribe?language=en-IN",
        content=b"RIFF",
        headers={"Content-Type": "audio/wav"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "VOICE_PROVIDER_NOT_CONFIGURED"


def test_transcription_returns_mocked_provider_result(client) -> None:
    class MockSpeechProvider:
        async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str:
            assert audio == b"short-wav"
            assert language is AssistantLanguage.HINDI
            return "अस्पताल का समय"

    app.dependency_overrides[get_speech_provider] = lambda: MockSpeechProvider()
    response = client.post(
        "/api/v1/voice/transcribe?language=hi-IN",
        content=b"short-wav",
        headers={"Content-Type": "audio/wav"},
    )

    assert response.status_code == 200
    assert response.json() == {"text": "अस्पताल का समय", "language": "hi-IN"}
    assert response.headers["cache-control"] == "no-store"


def test_azure_speech_adapter_uses_selected_locale_and_hides_provider_errors() -> None:
    settings = get_settings().model_copy(
        update={
            "azure_speech_key": SecretStr("speech-test-secret"),
            "azure_speech_endpoint": "https://voicecare-test.cognitiveservices.azure.com",
        }
    )
    captured: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers["Ocp-Apim-Subscription-Key"]
        captured["body"] = request.read().decode("latin-1")
        return httpx.Response(200, json={"combinedPhrases": [{"text": "Configured hours"}]})

    async def run() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            adapter = AzureSpeechAdapter(settings, client)
            return await adapter.transcribe(b"test-wav", AssistantLanguage.GUJARATI)

    transcript = asyncio.run(run())
    body = str(captured["body"])
    assert transcript == "Configured hours"
    assert "api-version=2025-10-15" in str(captured["url"])
    assert "gu-IN" in body
    assert captured["authorization"] == "speech-test-secret"

    def fail(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        return httpx.Response(401, text="provider detail containing private information")

    async def run_failure() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
            adapter = AzureSpeechAdapter(settings, client)
            await adapter.transcribe(b"test-wav", AssistantLanguage.HINDI)

    with pytest.raises(SpeechProviderError) as error:
        asyncio.run(run_failure())
    assert "private information" not in str(error.value)


def test_azure_speech_synthesis_failure_is_sanitized() -> None:
    settings = get_settings().model_copy(
        update={
            "azure_speech_key": SecretStr("speech-test-secret"),
            "azure_speech_endpoint": "https://voicecare-test.cognitiveservices.azure.com",
        }
    )

    def fail(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        return httpx.Response(429, text="provider detail containing private information")

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
            adapter = AzureSpeechAdapter(settings, client)
            await adapter.synthesize("Hello", AssistantLanguage.ENGLISH_INDIA)

    with pytest.raises(SpeechProviderError) as error:
        asyncio.run(run())
    assert "private information" not in str(error.value)


def test_azure_speech_synthesis_uses_locale_voice_and_escapes_text() -> None:
    settings = get_settings().model_copy(
        update={
            "azure_speech_key": SecretStr("speech-test-secret"),
            "azure_speech_endpoint": "https://voicecare-test.cognitiveservices.azure.com",
        }
    )
    captured: dict[str, str] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = request.read().decode("utf-8")
        return httpx.Response(200, content=b"fake-mp3")

    async def run() -> bytes:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            adapter = AzureSpeechAdapter(settings, client)
            return await adapter.synthesize("A & B", AssistantLanguage.HINDI)

    audio = asyncio.run(run())
    assert audio == b"fake-mp3"
    assert captured["url"].endswith("/tts/cognitiveservices/v1")
    assert 'xml:lang="hi-IN"' in captured["body"]
    assert "hi-IN-SwaraNeural" in captured["body"]
    assert "A &amp; B" in captured["body"]


def test_rate_limiter_prunes_expired_buckets_and_legacy_sessions_are_bounded() -> None:
    from uuid import uuid4

    from app.services.rate_limit import InMemoryRateLimiter
    from app.services.voice_assistant import (
        MAX_CONVERSATION_SESSIONS,
        _CONVERSATION_TURNS,
        _remember_turn,
    )

    limiter = InMemoryRateLimiter(max_requests=2, window_seconds=10, max_buckets=3)
    assert limiter.check("ip-1", now=0.0) is True
    assert limiter.check("ip-2", now=0.0) is True
    assert limiter.check("ip-3", now=0.0) is True
    # After window expires, checking a 4th key triggers pruning of stale buckets.
    assert limiter.check("ip-4", now=20.0) is True
    assert set(limiter._buckets.keys()) == {"ip-4"}

    _CONVERSATION_TURNS.clear()
    try:
        for idx in range(MAX_CONVERSATION_SESSIONS + 5):
            _remember_turn(uuid4(), f"turn {idx}")
        assert len(_CONVERSATION_TURNS) == MAX_CONVERSATION_SESSIONS
    finally:
        _CONVERSATION_TURNS.clear()
