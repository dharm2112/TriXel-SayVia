from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models import Hospital, VoiceConversationSession
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.rate_limit import voice_rate_limiter
from app.services.voice_sessions import (
    ABSOLUTE_TTL,
    IDLE_TTL,
    MAX_SESSION_TURNS,
    VoiceSessionExpiredOrInvalid,
    cleanup_expired_voice_sessions,
    create_voice_session,
    get_active_voice_session,
    hash_capability_token,
    record_voice_turn,
)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    voice_rate_limiter.reset()


def test_create_voice_session_requires_consent(client, db_session) -> None:
    seed_demo_data(db_session)

    denied = client.post(
        "/api/v1/voice/sessions",
        json={"language": "en-IN", "consent_acknowledged": False},
    )
    assert denied.status_code == 422
    assert denied.json()["detail"]["code"] == "CONSENT_REQUIRED"

    created = client.post(
        "/api/v1/voice/sessions",
        json={"language": "hi-IN", "consent_acknowledged": True},
    )
    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    assert len(body["session_token"]) >= 32
    assert body["language"] == "hi-IN"
    assert body["idle_timeout_seconds"] == int(IDLE_TTL.total_seconds())
    assert body["max_turns"] == MAX_SESSION_TURNS

    # Raw token is never stored in DB; only its SHA-256 hash is stored.
    stored = db_session.scalar(select(VoiceConversationSession))
    assert stored is not None
    assert stored.token_hash != body["session_token"]
    assert stored.token_hash == hash_capability_token(body["session_token"])


def test_session_records_bounded_turns_and_clears_current_session(client, db_session) -> None:
    seed_demo_data(db_session)
    created = client.post(
        "/api/v1/voice/sessions",
        json={"language": "en-IN", "consent_acknowledged": True},
    )
    token = created.json()["session_token"]
    headers = {"X-Voice-Session": token}

    for i in range(MAX_SESSION_TURNS + 3):
        resp = client.post(
            "/api/v1/voice/respond",
            json={"text": f"When are you open? {i}", "language": "en-IN"},
            headers=headers,
        )
        assert resp.status_code == 200

    stored = db_session.scalar(select(VoiceConversationSession))
    assert stored is not None
    assert len(stored.turns) == MAX_SESSION_TURNS
    assert stored.turns[0]["text"].endswith("3")
    assert stored.turns[-1]["text"].endswith(str(MAX_SESSION_TURNS + 2))

    cleared = client.delete("/api/v1/voice/sessions/current", headers=headers)
    assert cleared.status_code == 204
    assert cleared.headers["cache-control"] == "no-store"

    db_session.refresh(stored)
    assert stored.turns == []
    assert stored.cleared_at is not None

    # Reusing a cleared token is rejected.
    after_clear = client.post(
        "/api/v1/voice/respond",
        json={"text": "When are you open?", "language": "en-IN"},
        headers=headers,
    )
    assert after_clear.status_code == 401
    assert after_clear.json()["detail"]["code"] == "SESSION_EXPIRED"


def test_session_expiry_idle_and_absolute(db_session) -> None:
    seed_demo_data(db_session)
    t0 = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    hospital = db_session.scalar(select(Hospital))
    assert hospital is not None

    session, token = create_voice_session(
        db_session,
        hospital_id=hospital.hospital_id,
        locale=AssistantLanguage.GUJARATI,
        consent_acknowledged=True,
        now=t0,
    )
    record_voice_turn(
        db_session,
        session=session,
        text="નમસ્કાર",
        locale=AssistantLanguage.GUJARATI,
        now=t0 + timedelta(minutes=5),
    )

    # Active before idle timeout
    active = get_active_voice_session(
        db_session,
        token=token,
        hospital_id=hospital.hospital_id,
        now=t0 + timedelta(minutes=19),
    )
    assert active.session_id == session.session_id

    # Idle expired at 5 + 15 = 20 min
    with pytest.raises(VoiceSessionExpiredOrInvalid):
        get_active_voice_session(
            db_session,
            token=token,
            hospital_id=hospital.hospital_id,
            now=t0 + timedelta(minutes=20),
        )

    # Absolute expiry at 60 min even if recently used
    session.last_used_at = t0 + timedelta(minutes=55)
    db_session.commit()
    with pytest.raises(VoiceSessionExpiredOrInvalid):
        get_active_voice_session(
            db_session,
            token=token,
            hospital_id=hospital.hospital_id,
            now=t0 + ABSOLUTE_TTL,
        )

    removed = cleanup_expired_voice_sessions(db_session, now=t0 + ABSOLUTE_TTL)
    assert removed == 1


def test_session_hospital_and_user_isolation(db_session) -> None:
    seed_demo_data(db_session)
    hospital = db_session.scalar(select(Hospital))
    assert hospital is not None

    other_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
    db_session.add(
        Hospital(
            hospital_id=other_hospital_id,
            name="Other Hospital",
            address="Other Address",
            phone="+91-00000-00002",
            opening_hours="09:00-17:00",
            timezone="Asia/Kolkata",
        )
    )
    db_session.commit()

    _, token = create_voice_session(
        db_session,
        hospital_id=hospital.hospital_id,
        locale=AssistantLanguage.ENGLISH_INDIA,
        consent_acknowledged=True,
    )

    with pytest.raises(VoiceSessionExpiredOrInvalid):
        get_active_voice_session(
            db_session,
            token=token,
            hospital_id=other_hospital_id,
        )

    with pytest.raises(VoiceSessionExpiredOrInvalid):
        get_active_voice_session(
            db_session,
            token="guessed-invalid-token",
            hospital_id=hospital.hospital_id,
        )


def test_voice_rate_limit_blocks_spam_but_never_emergency(client, db_session) -> None:
    seed_demo_data(db_session)
    voice_rate_limiter.max_requests = 2
    try:
        for _ in range(2):
            ok = client.post(
                "/api/v1/voice/respond",
                json={"text": "When are you open?", "language": "en-IN"},
            )
            assert ok.status_code == 200

        blocked = client.post(
            "/api/v1/voice/respond",
            json={"text": "When are you open?", "language": "en-IN"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["detail"]["code"] == "VOICE_RATE_LIMITED"

        emergency = client.post(
            "/api/v1/voice/respond",
            json={"text": "I have chest pain", "language": "en-IN"},
        )
        assert emergency.status_code == 200
        assert emergency.json()["kind"] == "human_help"
    finally:
        voice_rate_limiter.max_requests = 60
        voice_rate_limiter.reset()


def test_turns_endpoint_records_user_and_assistant_history(client, db_session) -> None:
    seed_demo_data(db_session)
    created = client.post(
        "/api/v1/voice/sessions",
        json={"language": "en-IN", "consent_acknowledged": True},
    )
    token = created.json()["session_token"]
    resp = client.post(
        "/api/v1/voice/turns",
        json={"text": "When are you open?", "language": "en-IN"},
        headers={"X-Voice-Session": token},
    )
    assert resp.status_code == 200
    stored = db_session.scalar(select(VoiceConversationSession))
    assert stored is not None
    assert len(stored.turns) == 2
    assert stored.turns[0]["role"] == "user"
    assert stored.turns[1]["role"] == "assistant"
    assert stored.turns[1]["text"] == resp.json()["decision"]["response_text"]
