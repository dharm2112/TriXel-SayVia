from datetime import datetime, timedelta, timezone

import pytest

from app.models import Appointment, QueueEntry
from app.seed import seed_demo_data


def _create_voice_session(client, language: str) -> str:
    res = client.post(
        "/api/v1/voice/sessions",
        json={"consent_acknowledged": True, "language": language},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["session_token"]


@pytest.mark.parametrize(
    ("language", "phrases"),
    [
        (
            "en-IN",
            [
                "I want to book an appointment",
                "I have fever and cough",
                "My name is Asha Patel",
                "32",
                "9876543210",
                "first doctor",
                "1",
                "Yes, confirm",
                "What is my queue status?",
            ],
        ),
        (
            "hi-IN",
            [
                "मुझे अपॉइंटमेंट बुक करना है",
                "मुझे बुखार है",
                "मेरा नाम रोहन मेहता है",
                "29",
                "9876543212",
                "1",
                "1",
                "हाँ, कन्फर्म",
                "मेरा टोकन नंबर और कतार स्थिति क्या है?",
            ],
        ),
        (
            "gu-IN",
            [
                "મારે મુલાકાત બુક કરવી છે",
                "મને તાવ છે",
                "મારું નામ મીરા શાહ છે",
                "35",
                "9876543213",
                "1",
                "1",
                "હા, કન્ફર્મ",
                "મારો ટોકન નંબર અને લાઇન સ્થિતિ શું છે?",
            ],
        ),
    ],
)
def test_end_to_end_voice_booking_and_queue_multilingual(
    client,
    db_session,
    language: str,
    phrases: list[str],
) -> None:
    seed_demo_data(db_session)
    db_session.commit()

    token = _create_voice_session(client, language)
    headers = {"X-Voice-Session": token}

    responses = []
    for phrase in phrases:
        res = client.post(
            "/api/v1/voice/turns",
            headers=headers,
            json={"text": phrase, "language": language},
        )
        assert res.status_code == 200, (language, phrase, res.text)
        responses.append(res.json())

    confirm_resp = responses[-2]
    assert confirm_resp["execution_status"] == "executed"
    meta = confirm_resp["booking_metadata"]
    assert meta["step"] == "completed"
    assert meta["last_token_number"].startswith("A-")
    assert meta["last_token_number"] in confirm_resp["decision"]["response_text"]

    queue_resp = responses[-1]
    assert queue_resp["execution_status"] == "executed"
    q_meta = queue_resp["booking_metadata"]["queue_status"]
    assert q_meta["token_number"] == meta["last_token_number"]
    assert q_meta["status"] == "scheduled"

    # Emergency mid-booking must still trigger 112 pre-gate immediately
    tok2 = _create_voice_session(client, language)
    client.post(
        "/api/v1/voice/turns",
        headers={"X-Voice-Session": tok2},
        json={"text": phrases[0], "language": language},
    )
    emerg = client.post(
        "/api/v1/voice/turns",
        headers={"X-Voice-Session": tok2},
        json={"text": "I have severe chest pain", "language": language},
    )
    assert emerg.status_code == 200
    assert emerg.json()["decision"]["human_escalation_required"] is True
