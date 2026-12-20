from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.permissions import StaffRole
from app.config import get_settings
from app.models import Appointment, AppointmentSlot, QueueEntry
from app.seed import seed_demo_data


def _create_voice_session(client, language: str = "en-IN") -> str:
    resp = client.post(
        "/api/v1/voice/sessions",
        json={"language": language, "consent_acknowledged": True},
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["session_token"]


def _voice_turn(client, token: str, text: str, language: str = "en-IN") -> dict:
    resp = client.post(
        "/api/v1/voice/turns",
        headers={"X-Voice-Session": token},
        json={"text": text, "language": language},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_e2e_two_patients_queue_lifecycle_cancel_and_metrics(
    client, create_staff_context, db_session: Session
) -> None:
    seed_demo_data(db_session)
    db_session.commit()
    cookies, headers = create_staff_context(role=StaffRole.HOSPITAL_ADMIN)

    # Test Case 1: First patient books via voice
    s1 = _create_voice_session(client)
    _voice_turn(client, s1, "I want to book an appointment")
    _voice_turn(client, s1, "I have fever and weakness")
    _voice_turn(client, s1, "Aarav Mehta")
    _voice_turn(client, s1, "34")
    r_docs = _voice_turn(client, s1, "9876543210")
    assert "Dr." in r_docs["decision"]["response_text"]

    r_slots = _voice_turn(client, s1, "1")
    booked_slot_id = r_slots["booking_metadata"]["candidate_slots"][0]["slot_id"]
    _voice_turn(client, s1, "1")
    r_done1 = _voice_turn(client, s1, "Yes confirm")
    assert r_done1["execution_status"] == "executed"
    token1 = r_done1["booking_metadata"]["last_token_number"]
    apt1_id = r_done1["booking_metadata"]["last_appointment_id"]
    assert token1 == "A-101"

    # Slot must now be booked
    slot1 = db_session.scalar(
        select(AppointmentSlot).where(AppointmentSlot.slot_id == UUID(booked_slot_id))
    )
    assert slot1 is not None and slot1.status == "booked"

    # Test Case 2: Second patient books — first slot must not be offered; gets A-102
    s2 = _create_voice_session(client)
    _voice_turn(client, s2, "I want to book an appointment")
    _voice_turn(client, s2, "I have fever and cold")
    _voice_turn(client, s2, "Diya Shah")
    _voice_turn(client, s2, "29")
    _voice_turn(client, s2, "9876543211")
    r_slots2 = _voice_turn(client, s2, "1")
    offered_slot_ids = [s["slot_id"] for s in r_slots2["booking_metadata"]["candidate_slots"]]
    assert booked_slot_id not in offered_slot_ids

    _voice_turn(client, s2, "1")
    r_done2 = _voice_turn(client, s2, "Yes confirm")
    token2 = r_done2["booking_metadata"]["last_token_number"]
    apt2_id = r_done2["booking_metadata"]["last_appointment_id"]
    assert token2 == "A-102"

    # Test Case 3: Staff queue management (check in -> call next -> serving -> complete -> call next A-102)
    pub_before = client.get("/api/v1/queue/status?token_number=A-101")
    assert pub_before.status_code == 200
    assert pub_before.json()["status"] == "scheduled"
    q_date = pub_before.json()["queue_date"]

    for aid in (apt1_id, apt2_id):
        ci = client.post(
            f"/api/v1/staff/queue/check-in/{aid}",
            headers=headers,
            cookies=cookies,
            json={"allow_override": True, "override_reason": "E2E arrival"},
        )
        assert ci.status_code == 200, ci.text

    call1 = client.post(
        "/api/v1/staff/queue/call-next",
        headers=headers,
        cookies=cookies,
        json={"queue_date": q_date},
    )
    assert call1.status_code == 200
    assert call1.json()["token_number"] == "A-101"
    q1_id = call1.json()["queue_entry_id"]

    serve1 = client.patch(f"/api/v1/staff/queue/{q1_id}", headers=headers, cookies=cookies, json={"status": "serving"})
    assert serve1.status_code == 200
    assert serve1.json()["status"] == "serving"

    # Public queue status reflects serving
    pub_q1 = client.get("/api/v1/queue/status?token_number=A-101")
    assert pub_q1.status_code == 200
    assert pub_q1.json()["status"] == "serving"
    assert pub_q1.json()["current_serving_token"] == "A-101"

    comp1 = client.patch(f"/api/v1/staff/queue/{q1_id}", headers=headers, cookies=cookies, json={"status": "completed"})
    assert comp1.status_code == 200
    apt1 = db_session.scalar(select(Appointment).where(Appointment.appointment_id == UUID(apt1_id)))
    assert apt1 is not None and apt1.status == "completed"

    # Test Case 4: Cancellation of A-102 restores slot and cancels queue entry
    cancel2 = client.post(f"/api/v1/staff/appointments/{apt2_id}/cancel", headers=headers, cookies=cookies)
    assert cancel2.status_code == 200
    assert cancel2.json()["status"] == "cancelled"

    q2 = db_session.scalar(select(QueueEntry).where(QueueEntry.appointment_id == UUID(apt2_id)))
    assert q2 is not None and q2.status == "cancelled"

    apt2 = db_session.scalar(select(Appointment).where(Appointment.appointment_id == UUID(apt2_id)))
    assert apt2 is not None
    restored_slot = db_session.scalar(
        select(AppointmentSlot).where(AppointmentSlot.slot_id == apt2.slot_id)
    )
    assert restored_slot is not None and restored_slot.status == "available"

    # Test Case 6 & Admin Metrics + Department/Hospital CRUD
    metrics = client.get("/api/v1/staff/metrics", headers=headers, cookies=cookies)
    assert metrics.status_code == 200
    m = metrics.json()
    assert m["total_doctors"] >= 16
    assert m["total_patients"] == 2
    assert m["total_appointments"] == 2
    assert m["completed_appointments"] == 1
    assert m["cancelled_appointments"] == 1
    assert m["available_slots"] >= 1

    dept_resp = client.post(
        "/api/v1/staff/departments",
        headers=headers,
        cookies=cookies,
        json={"name": "Physiotherapy", "description": "Demo rehabilitation department"},
    )
    assert dept_resp.status_code == 201
    assert dept_resp.json()["name"] == "Physiotherapy"

    hosp_resp = client.patch(
        "/api/v1/staff/hospital-info",
        headers=headers,
        cookies=cookies,
        json={"opening_hours": "Mon-Sat, 08:00-20:00 (demo)"},
    )
    assert hosp_resp.status_code == 200
    assert hosp_resp.json()["opening_hours"] == "Mon-Sat, 08:00-20:00 (demo)"


def test_e2e_concurrent_voice_booking_same_slot_conflict(
    client, db_session: Session
) -> None:
    seed_demo_data(db_session)

    s1 = _create_voice_session(client)
    s2 = _create_voice_session(client)

    for s, name, mobile in ((s1, "Patient One", "9999900001"), (s2, "Patient Two", "9999900002")):
        _voice_turn(client, s, "I want to book an appointment")
        _voice_turn(client, s, "I have skin rash")
        _voice_turn(client, s, name)
        _voice_turn(client, s, "30")
        _voice_turn(client, s, mobile)
        _voice_turn(client, s, "1")
        _voice_turn(client, s, "1")  # Both select the exact same first slot!

    # Session 1 confirms first -> succeeds
    r1 = _voice_turn(client, s1, "Yes confirm")
    assert r1["execution_status"] == "executed"
    assert r1["booking_metadata"]["last_token_number"] == "A-101"

    # Session 2 confirms second -> conflict! No duplicate appointment or token
    r2 = _voice_turn(client, s2, "Yes confirm")
    assert r2["execution_status"] != "executed"
    assert (r2.get("booking_metadata") or {}).get("last_token_number") is None
    reply_lower = r2["decision"]["response_text"].lower()
    assert "booked" in reply_lower or "available" in reply_lower

    apts = db_session.scalars(
        select(Appointment).where(Appointment.hospital_id == get_settings().hospital_id)
    ).all()
    assert len(apts) == 1
    entries = db_session.scalars(
        select(QueueEntry).where(QueueEntry.hospital_id == get_settings().hospital_id)
    ).all()
    assert len(entries) == 1
