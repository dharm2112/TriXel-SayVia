"""Phase 1 edge-case tests: concurrency, idempotency, fresh conflict alternatives, overlaps, and no guessed DOB."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Appointment, AppointmentSlot, Department, Doctor, Patient, QueueEntry
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.booking import (
    BookingConflictError,
    BookingNotFoundError,
    book_appointment_atomic,
)
from app.services.rate_limit import voice_rate_limiter


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    voice_rate_limiter.reset()


def _register_patient(client, cookies, headers, *, name: str = "Asha Test", mobile: str = "+919876543210") -> str:
    resp = client.post(
        "/api/v1/staff/patients",
        json={
            "full_name": name,
            "date_of_birth": "1992-01-01",
            "gender": "female",
            "mobile_number": mobile,
        },
        headers=headers,
        cookies=cookies,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["patient_id"]


def _available_slots(db_session: Session) -> list[tuple[AppointmentSlot, Doctor]]:
    rows = db_session.execute(
        select(AppointmentSlot, Doctor)
        .join(
            Doctor,
            (Doctor.hospital_id == AppointmentSlot.hospital_id)
            & (Doctor.doctor_id == AppointmentSlot.doctor_id),
        )
        .where(AppointmentSlot.status == "available")
        .order_by(AppointmentSlot.starts_at.asc())
    ).all()
    return [(s, d) for s, d in rows]


def test_staff_idempotency_key_replay_and_mismatch_conflict(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("receptionist")
    p1 = _register_patient(client, cookies, headers)
    slots = _available_slots(db_session)
    assert len(slots) >= 2
    slot1, doc1 = slots[0]
    slot2, doc2 = slots[1]

    body1 = {
        "patient_id": p1,
        "department_id": str(doc1.department_id),
        "doctor_id": str(doc1.doctor_id),
        "slot_id": str(slot1.slot_id),
    }
    idem_headers = {**headers, "Idempotency-Key": "staff-req-001"}

    first = client.post("/api/v1/staff/appointments", json=body1, headers=idem_headers, cookies=cookies)
    assert first.status_code == 201, first.text

    # Retry with exact same Idempotency-Key + payload returns same receipt without duplicate rows
    retry = client.post("/api/v1/staff/appointments", json=body1, headers=idem_headers, cookies=cookies)
    assert retry.status_code == 201, retry.text
    assert retry.json()["appointment_id"] == first.json()["appointment_id"]

    total_appts = db_session.scalar(select(func.count()).select_from(Appointment))
    total_queue = db_session.scalar(select(func.count()).select_from(QueueEntry))
    assert total_appts == 1
    assert total_queue == 1

    # Reusing the same Idempotency-Key with a different slot must fail with 409 IDEMPOTENCY_KEY_CONFLICT
    body2 = {
        "patient_id": p1,
        "department_id": str(doc2.department_id),
        "doctor_id": str(doc2.doctor_id),
        "slot_id": str(slot2.slot_id),
    }
    mismatch = client.post("/api/v1/staff/appointments", json=body2, headers=idem_headers, cookies=cookies)
    assert mismatch.status_code == 409
    assert mismatch.json()["detail"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_two_users_racing_for_one_slot_produce_one_booking(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("receptionist")
    p1 = _register_patient(client, cookies, headers, name="Racer One", mobile="+919876543211")
    p2 = _register_patient(client, cookies, headers, name="Racer Two", mobile="+919876543212")
    slot, doc = _available_slots(db_session)[0]

    async def race() -> list[object]:
        return await asyncio.gather(
            book_appointment_atomic(
                db_session,
                hospital_id=doc.hospital_id,
                patient_id=UUID(p1),
                department_id=doc.department_id,
                doctor_id=doc.doctor_id,
                slot_id=slot.slot_id,
                scope="staff",
            ),
            book_appointment_atomic(
                db_session,
                hospital_id=doc.hospital_id,
                patient_id=UUID(p2),
                department_id=doc.department_id,
                doctor_id=doc.doctor_id,
                slot_id=slot.slot_id,
                scope="staff",
            ),
            return_exceptions=True,
        )

    outcomes = asyncio.run(race())
    successes = [o for o in outcomes if not isinstance(o, Exception)]
    conflicts = [o for o in outcomes if isinstance(o, BookingConflictError)]
    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0].code == "SLOT_UNAVAILABLE"


def test_voice_slot_conflict_fetches_fresh_alternatives_and_no_guessed_dob(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    db_session.commit()
    cookies, headers = create_staff_context("receptionist")
    staff_patient = _register_patient(client, cookies, headers, name="Asha Patel", mobile="+919876543210")

    # Start voice session and reach confirm step
    sess = client.post(
        "/api/v1/voice/sessions",
        json={"consent_acknowledged": True, "language": "en-IN"},
    )
    assert sess.status_code == 201
    v_headers = {"X-Voice-Session": sess.json()["session_token"]}

    for phrase in (
        "Book an appointment",
        "I have fever and cough",
        "My name is Asha Patel",
        "34",
        "9876543210",
        "1",
        "1",
    ):
        r = client.post("/api/v1/voice/turns", headers=v_headers, json={"text": phrase, "language": "en-IN"})
        assert r.status_code == 200, r.text

    # Before voice user confirms, staff books that exact slot!
    voice_meta = r.json()["booking_metadata"]
    taken_slot_id = voice_meta["slot_id"]
    taken_doc_id = voice_meta["doctor_id"]
    taken_dept_id = voice_meta["department_id"]

    staff_book = client.post(
        "/api/v1/staff/appointments",
        json={
            "patient_id": staff_patient,
            "department_id": taken_dept_id,
            "doctor_id": taken_doc_id,
            "slot_id": taken_slot_id,
        },
        headers=headers,
        cookies=cookies,
    )
    assert staff_book.status_code == 201

    # Now voice user says "Yes, confirm" -> must see FRESH alternatives excluding taken_slot!
    conflict_resp = client.post(
        "/api/v1/voice/turns",
        headers=v_headers,
        json={"text": "Yes, confirm", "language": "en-IN"},
    )
    assert conflict_resp.status_code == 200
    meta = conflict_resp.json()["booking_metadata"]
    assert meta["step"] == "slot"
    fresh_slot_ids = [s["slot_id"] for s in meta["candidate_slots"]]
    assert taken_slot_id not in fresh_slot_ids
    assert len(fresh_slot_ids) >= 1

    # Choose the fresh alternative ("1") and confirm
    pick = client.post("/api/v1/voice/turns", headers=v_headers, json={"text": "1", "language": "en-IN"})
    assert pick.status_code == 200
    confirm = client.post("/api/v1/voice/turns", headers=v_headers, json={"text": "Yes, confirm", "language": "en-IN"})
    assert confirm.status_code == 200
    assert confirm.json()["execution_status"] == "executed"
    assert confirm.json()["booking_metadata"]["step"] == "completed"

    # Verify voice-created patient has NO guessed Jan 1 DOB and did NOT overwrite/link staff_patient!
    assert "confirm_idempotency_key" not in confirm.json()["booking_metadata"]
    voice_patient_id = UUID(confirm.json()["booking_metadata"]["patient_id"])
    assert str(voice_patient_id) != staff_patient
    voice_patient = db_session.get(Patient, voice_patient_id)
    assert voice_patient is not None
    assert voice_patient.date_of_birth is None
    assert voice_patient.reported_age_years == 34
    assert voice_patient.age_observed_at is not None
    assert voice_patient.identity_verification_status == "unverified_voice"

    # Staff patient read & partial update must work cleanly with date_of_birth=None
    profile = client.get(f"/api/v1/staff/patients/{voice_patient_id}", headers=headers, cookies=cookies)
    assert profile.status_code == 200
    assert profile.json()["date_of_birth"] is None

    patched = client.patch(
        f"/api/v1/staff/patients/{voice_patient_id}",
        json={"address": "Sector 10, Gandhinagar"},
        headers=headers,
        cookies=cookies,
    )
    assert patched.status_code == 200
    assert patched.json()["date_of_birth"] is None
    assert patched.json()["address"] == "Sector 10, Gandhinagar"


def test_excessively_long_idempotency_key_rejected_and_rollback_on_queue_failure(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_demo_data(db_session)
    slot, doc = _available_slots(db_session)[0]
    p1 = Patient(
        patient_id=uuid4(),
        hospital_id=doc.hospital_id,
        full_name="Rollback Patient",
        full_name_key="rollback patient",
        date_of_birth=date(1992, 1, 1),
        identity_verification_status="verified",
        gender="female",
        mobile_number="+919876543288",
        status="active",
    )
    db_session.add(p1)
    db_session.commit()

    from app.services.booking import BookingValidationError

    with pytest.raises(BookingValidationError) as key_exc:
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=doc.hospital_id,
                patient_id=p1.patient_id,
                department_id=doc.department_id,
                doctor_id=doc.doctor_id,
                slot_id=slot.slot_id,
                scope="staff",
                idempotency_key="k" * 129,
            )
        )
    assert key_exc.value.code == "INVALID_IDEMPOTENCY_KEY"

    # Simulate queue allocation failure -> provisional patient, slot claim, appointment, and audit must all roll back!
    def boom(*_args, **_kwargs):
        raise RuntimeError("queue allocation failed")

    monkeypatch.setattr("app.services.booking.allocate_queue_entry", boom)
    from app.services.booking import ProvisionalPatientInput, compute_voice_confirmation_hash

    fp = compute_voice_confirmation_hash(
        hospital_id=doc.hospital_id,
        voice_session_id=None,
        full_name_key="ghost patient",
        reported_age_years=40,
        mobile_number="+919876543277",
        department_id=doc.department_id,
        doctor_id=doc.doctor_id,
        slot_id=slot.slot_id,
    )
    with pytest.raises(RuntimeError, match="queue allocation failed"):
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=doc.hospital_id,
                provisional_patient=ProvisionalPatientInput(
                    full_name="Ghost Patient",
                    full_name_key="ghost patient",
                    reported_age_years=40,
                    age_observed_at=date.today(),
                    mobile_number="+919876543277",
                ),
                department_id=doc.department_id,
                doctor_id=doc.doctor_id,
                slot_id=slot.slot_id,
                scope="voice",
                idempotency_key="voice-rollback-001",
                voice_fingerprint=fp,
            )
        )

    assert db_session.scalar(select(Patient).where(Patient.full_name_key == "ghost patient")) is None
    assert db_session.scalar(select(Appointment)) is None
    db_session.refresh(slot)
    assert slot.status == "available"


def test_voice_confirmation_replay_after_lost_response_and_ws_failure_tolerance(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_demo_data(db_session)
    slot, doc = _available_slots(db_session)[0]

    # WebSocket broadcast failure after commit must NOT fail the booking
    async def ws_fail(*_args, **_kwargs):
        raise RuntimeError("ws down")

    monkeypatch.setattr("app.services.booking.queue_ws_manager.broadcast", ws_fail)

    from app.services.booking import ProvisionalPatientInput, compute_voice_confirmation_hash

    v_sess_id = uuid4()
    fp = compute_voice_confirmation_hash(
        hospital_id=doc.hospital_id,
        voice_session_id=v_sess_id,
        full_name_key="replay user",
        reported_age_years=28,
        mobile_number="+919876543266",
        department_id=doc.department_id,
        doctor_id=doc.doctor_id,
        slot_id=slot.slot_id,
    )
    prov = ProvisionalPatientInput(
        full_name="Replay User",
        full_name_key="replay user",
        reported_age_years=28,
        age_observed_at=date.today(),
        mobile_number="+919876543266",
    )

    res1 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=doc.hospital_id,
            provisional_patient=prov,
            department_id=doc.department_id,
            doctor_id=doc.doctor_id,
            slot_id=slot.slot_id,
            scope="voice",
            idempotency_key="voice-confirm-1",
            voice_session_id=v_sess_id,
            voice_fingerprint=fp,
        )
    )
    assert res1.is_replay is False

    # Simulated lost response -> retry with same confirmation key & normalized inputs (NO patient_id yet)
    res2 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=doc.hospital_id,
            provisional_patient=prov,
            department_id=doc.department_id,
            doctor_id=doc.doctor_id,
            slot_id=slot.slot_id,
            scope="voice",
            idempotency_key="voice-confirm-1",
            voice_session_id=v_sess_id,
            voice_fingerprint=fp,
        )
    )
    assert res2.is_replay is True
    assert res2.appointment.appointment_id == res1.appointment.appointment_id
    assert res2.token_number == res1.token_number
    assert db_session.scalar(select(func.count()).select_from(Patient)) == 1
    assert db_session.scalar(select(func.count()).select_from(Appointment)) == 1

    # Changed inputs with same key -> IDEMPOTENCY_KEY_CONFLICT without creating a second patient
    changed_fp = compute_voice_confirmation_hash(
        hospital_id=doc.hospital_id,
        voice_session_id=v_sess_id,
        full_name_key="different person",
        reported_age_years=28,
        mobile_number="+919876543266",
        department_id=doc.department_id,
        doctor_id=doc.doctor_id,
        slot_id=slot.slot_id,
    )
    with pytest.raises(BookingConflictError) as exc_info:
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=doc.hospital_id,
                provisional_patient=prov,
                department_id=doc.department_id,
                doctor_id=doc.doctor_id,
                slot_id=slot.slot_id,
                scope="voice",
                idempotency_key="voice-confirm-1",
                voice_session_id=v_sess_id,
                voice_fingerprint=changed_fp,
            )
        )
    assert exc_info.value.code == "IDEMPOTENCY_KEY_CONFLICT"
    assert db_session.scalar(select(func.count()).select_from(Patient)) == 1


def test_overlapping_patient_appointment_interval_and_past_slot_rejected(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    slots = _available_slots(db_session)
    slot1, doc1 = slots[0]
    p1 = Patient(
        patient_id=uuid4(),
        hospital_id=doc1.hospital_id,
        full_name="Overlap Patient",
        full_name_key="overlap patient",
        date_of_birth=date(1992, 1, 1),
        identity_verification_status="verified",
        gender="female",
        mobile_number="+919876543299",
        status="active",
    )
    db_session.add(p1)
    db_session.commit()

    other_doc = db_session.scalar(
        select(Doctor).where(Doctor.hospital_id == doc1.hospital_id, Doctor.doctor_id != doc1.doctor_id)
    )
    assert other_doc is not None

    # Create an overlapping slot with a DIFFERENT start time (+15 mins) for other_doc
    overlap_slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=doc1.hospital_id,
        doctor_id=other_doc.doctor_id,
        starts_at=slot1.starts_at + timedelta(minutes=15),
        ends_at=slot1.ends_at + timedelta(minutes=15),
        status="available",
        is_demo_schedule=True,
    )
    # Create a past slot
    past_slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=doc1.hospital_id,
        doctor_id=other_doc.doctor_id,
        starts_at=datetime.now(timezone.utc) - timedelta(hours=2),
        ends_at=datetime.now(timezone.utc) - timedelta(hours=1, minutes=30),
        status="available",
        is_demo_schedule=True,
    )
    db_session.add_all([overlap_slot, past_slot])
    db_session.commit()

    # Book first slot
    r1 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=doc1.hospital_id,
            patient_id=p1.patient_id,
            department_id=doc1.department_id,
            doctor_id=doc1.doctor_id,
            slot_id=slot1.slot_id,
            scope="staff",
        )
    )
    assert r1.appointment.appointment_id is not None

    # Overlapping interval for same patient must be rejected
    with pytest.raises(BookingConflictError) as overlap_exc:
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=doc1.hospital_id,
                patient_id=p1.patient_id,
                department_id=other_doc.department_id,
                doctor_id=other_doc.doctor_id,
                slot_id=overlap_slot.slot_id,
                scope="staff",
            )
        )
    assert overlap_exc.value.code == "PATIENT_TIME_CONFLICT"

    # Past slot must be rejected
    with pytest.raises(BookingConflictError) as past_exc:
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=doc1.hospital_id,
                patient_id=p1.patient_id,
                department_id=other_doc.department_id,
                doctor_id=other_doc.doctor_id,
                slot_id=past_slot.slot_id,
                scope="staff",
            )
        )
    assert past_exc.value.code == "SLOT_UNAVAILABLE"
