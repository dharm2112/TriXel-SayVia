from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.auth.permissions import StaffRole
from app.seed import seed_demo_data


def _voice_session(client, language: str = "en-IN") -> str:
    res = client.post(
        "/api/v1/voice/sessions",
        json={"language": language, "consent_acknowledged": True},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["session_token"]


def _voice_turn(client, token: str, text: str, language: str = "en-IN") -> dict:
    res = client.post(
        "/api/v1/voice/turns",
        headers={"X-Voice-Session": token},
        json={"text": text, "language": language},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_doctor_search_and_location_endpoints(client, db_session: Session) -> None:
    seed_demo_data(db_session)
    db_session.commit()

    # Partial name search
    search_res = client.get("/api/v1/doctors/search?q=Mehta")
    assert search_res.status_code == 200
    items = search_res.json()
    assert len(items) == 1
    assert items[0]["display_name"] == "Dr. Riya Mehta"
    assert items[0]["room_number"] == "Room 108"
    assert items[0]["floor_number"] == "1st Floor"

    # Exact doctor location endpoint
    doc_id = items[0]["doctor_id"]
    loc_res = client.get(f"/api/v1/doctors/{doc_id}/location")
    assert loc_res.status_code == 200
    assert loc_res.json()["wing"] == "West Wing"


def test_voice_doctor_location_all_10_scenarios(
    client, create_staff_context, db_session: Session
) -> None:
    seed_demo_data(db_session)
    db_session.commit()
    cookies, headers = create_staff_context(role=StaffRole.HOSPITAL_ADMIN)

    # 1. Exact name (English)
    t_en = _voice_session(client, "en-IN")
    r1 = _voice_turn(client, t_en, "Where is Dr. Riya Mehta?", "en-IN")
    assert "Room 108" in r1["decision"]["response_text"]
    assert r1["booking_metadata"]["doctor_location"]["display_name"] == "Dr. Riya Mehta"

    # 2. Partial name
    r2 = _voice_turn(client, t_en, "Which room is Mehta sitting in?", "en-IN")
    assert "Room 108" in r2["decision"]["response_text"]

    # 3. Department query (multiple Cardiology doctors -> asks clarification)
    r3 = _voice_turn(client, t_en, "Cardiology doctor kya room mein hain?", "hi-IN")
    assert r3["execution_status"] == "awaiting_clarification"
    r3_pick = _voice_turn(client, t_en, "1", "hi-IN")
    assert "Room 201" in r3_pick["decision"]["response_text"]

    # 4. Multiple doctors with similar names ("Patel" -> Dr. Amit Patel, Dr. Jay Patel)
    r4 = _voice_turn(client, t_en, "Where is Dr. Patel?", "en-IN")
    assert r4["execution_status"] == "awaiting_clarification"
    r4_pick = _voice_turn(client, t_en, "1", "en-IN")
    assert "Room 101" in r4_pick["decision"]["response_text"]

    # 5. Unknown doctor
    r5 = _voice_turn(client, t_en, "Where is Dr. UnknownXYZ?", "en-IN")
    assert "could not find" in r5["decision"]["response_text"].lower()

    # 6. Missing room information
    depts = client.get("/api/v1/departments").json()
    no_room_doc = client.post(
        "/api/v1/staff/doctors",
        headers=headers,
        cookies=cookies,
        json={
            "department_id": depts[0]["department_id"],
            "display_name": "Dr. NoRoom Test",
            "specialty": "Cardiology",
            "profile_summary": "Doctor without room assigned yet.",
        },
    )
    assert no_room_doc.status_code == 201
    r6 = _voice_turn(client, t_en, "Where is Dr. NoRoom Test?", "en-IN")
    assert "unavailable" in r6["decision"]["response_text"].lower()
    assert r6["booking_metadata"]["doctor_location"]["room_number"] is None

    # 7. Gujarati voice query
    t_gu = _voice_session(client, "gu-IN")
    r7 = _voice_turn(client, t_gu, "Mare Dr. Mehta kya room ma chhe?", "gu-IN")
    assert "Room 108" in r7["decision"]["response_text"]

    # 8. Hindi voice query
    t_hi = _voice_session(client, "hi-IN")
    r8 = _voice_turn(client, t_hi, "Dr. Mehta ka room number kya hai?", "hi-IN")
    assert "Room 108" in r8["decision"]["response_text"]

    # 9. Navigation integration ("How do I reach Dr. Mira Example?")
    r9 = _voice_turn(client, t_en, "How do I reach Dr. Mira Example?", "en-IN")
    assert "Room 201" in r9["decision"]["response_text"]
    nav = r9["booking_metadata"]["doctor_location"]["navigation_route"]
    assert nav is not None and nav["total_distance_meters"] > 0

    # 10. Staff updates room number -> AI immediately returns updated room
    mira_id = r9["booking_metadata"]["doctor_location"]["doctor_id"]
    patch_res = client.patch(
        f"/api/v1/staff/doctors/{mira_id}",
        headers=headers,
        cookies=cookies,
        json={"room_number": "Room 999", "floor_number": "4th Floor"},
    )
    assert patch_res.status_code == 200
    r10 = _voice_turn(client, t_en, "Where is Dr. Mira Example?", "en-IN")
    assert "Room 999" in r10["decision"]["response_text"]
    assert "4th Floor" in r10["decision"]["response_text"]
