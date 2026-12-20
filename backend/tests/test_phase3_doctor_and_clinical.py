"""Phase 3 & Part A tests: 2-step recovery, voice redaction, DB WS tickets, notification cycles, doctor auth, reconciliation, encounters, versioning, and PG17 concurrency."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import os
import re
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    AuditEvent,
    ClinicalNoteVersion,
    Department,
    Doctor,
    DoctorStaffAssignment,
    Encounter,
    HospitalMembership,
    NotificationOutbox,
    Patient,
    QueueEntry,
    StaffUser,
    VoiceConversationSession,
)
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic, reschedule_appointment_atomic
from app.services.notifications import (
    get_local_email_capture,
    process_pending_outbox_batch,
    request_email_verification,
    verify_email_otp,
)
from app.services.queue import call_next_patient, check_in_queue_entry, get_hospital_local_date
from app.services.ws_queue import consume_db_ws_ticket, issue_db_ws_ticket


def _create_doctor_user_and_login(
    client: TestClient,
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    email: str,
) -> tuple[UUID, dict[str, str], dict[str, str]]:
    user = StaffUser(
        user_id=uuid4(),
        email=email,
        password_hash=hash_password("DoctorPass123!"),
        display_name="Dr. Auth User",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        HospitalMembership(
            membership_id=uuid4(),
            hospital_id=hospital_id,
            user_id=user.user_id,
            role=StaffRole.DOCTOR.value,
            is_active=True,
        )
    )
    db.add(
        DoctorStaffAssignment(
            assignment_id=uuid4(),
            hospital_id=hospital_id,
            user_id=user.user_id,
            doctor_id=doctor_id,
            is_active=True,
        )
    )
    db.commit()

    resp = client.post("/api/v1/auth/login", json={"email": email, "password": "DoctorPass123!"})
    assert resp.status_code == 200, resp.text
    cookies = dict(resp.cookies)
    headers = {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": cookies.get("voicecare_csrf", "")}
    return user.user_id, cookies, headers


def _seed_doc_and_slots(db: Session, *, hospital_id: UUID, name: str, count: int = 3) -> tuple[UUID, Doctor, list[AppointmentSlot]]:
    dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id).limit(1))
    assert dept is not None
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept.department_id,
        display_name=name,
        specialty="General Medicine",
        profile_summary=f"{name} profile",
        is_active=True,
    )
    db.add(doc)
    db.flush()
    now = datetime.now(timezone.utc)
    slots: list[AppointmentSlot] = []
    for i in range(count):
        s = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=hospital_id,
            doctor_id=doc.doctor_id,
            starts_at=now + timedelta(minutes=25 + (30 * i)),
            ends_at=now + timedelta(minutes=45 + (30 * i)),
            status="available",
        )
        db.add(s)
        slots.append(s)
    db.flush()
    return dept.department_id, doc, slots


def test_part_a_two_step_recovery_redaction_ws_ticket_and_notification_cycles(
    client: TestClient, db_session: Session, create_staff_context
) -> None:
    get_local_email_capture().sent.clear()
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    cookies, headers = create_staff_context(StaffRole.RECEPTIONIST.value)
    dept_id, doc, slots = _seed_doc_and_slots(db_session, hospital_id=hospital_id, name="Dr. PartA", count=4)
    p1 = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Part A Patient",
        full_name_key="part a patient",
        date_of_birth=date(1990, 5, 10),
        identity_verification_status="verified",
        gender="female",
        mobile_number="+919876530001",
        status="active",
    )
    db_session.add(p1)
    db_session.commit()

    b1 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hospital_id,
            patient_id=p1.patient_id,
            department_id=dept_id,
            doctor_id=doc.doctor_id,
            slot_id=slots[0].slot_id,
            scope="staff",
        )
    )
    check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, allow_override=True)
    asyncio.run(
        request_email_verification(
            db_session,
            hospital_id=hospital_id,
            appointment_id=b1.appointment.appointment_id,
            raw_email="parta@example.com",
            consent_enabled=True,
            locale="en-IN",
            email_provider=get_local_email_capture(),
        )
    )
    otp = re.search(r"\b(\d{6})\b", get_local_email_capture().sent[0].text_body).group(1)
    verify_email_otp(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, code=otp)
    db_session.commit()

    # Cycle 1 outbox job created
    outbox1 = db_session.scalar(select(NotificationOutbox).where(NotificationOutbox.appointment_id == b1.appointment.appointment_id))
    assert outbox1 is not None and outbox1.event_key.endswith(":c1")

    # 1. Existing tracking credential stays valid during 2-step recovery request!
    ex1 = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": b1.tracking_reference, "tracking_secret": b1.tracking_secret},
    )
    assert ex1.status_code == 200
    old_sess = ex1.json()["session_token"]

    rec_req = client.post("/api/v1/tracking/recover", json={"email": "parta@example.com"})
    assert rec_req.status_code == 200
    # Old session STILL works before OTP verification!
    assert client.get("/api/v1/tracking/me", headers={"X-Tracking-Session": old_sess}).status_code == 200

    rec_otp = re.search(r"\b(\d{6})\b", get_local_email_capture().sent[-1].text_body).group(1)
    rec_ver = client.post("/api/v1/tracking/recover/verify", json={"email": "parta@example.com", "code": rec_otp})
    assert rec_ver.status_code == 200
    new_sess = rec_ver.json()["session_token"]
    # Old session is now revoked; new session works
    assert client.get("/api/v1/tracking/me", headers={"X-Tracking-Session": old_sess}).status_code == 401
    assert client.get("/api/v1/tracking/me", headers={"X-Tracking-Session": new_sess}).status_code == 200

    # 2. DB-backed single-use WS ticket
    t_raw = issue_db_ws_ticket(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, doctor_id=doc.doctor_id)
    assert consume_db_ws_ticket(db_session, t_raw, hospital_id=hospital_id) is not None
    assert consume_db_ws_ticket(db_session, t_raw, hospital_id=hospital_id) is None

    # 3. Reschedule starts notification cycle 2 (c1 suppressed, c2 eligible!)
    resch = client.post(
        "/api/v1/tracking/me/reschedule",
        headers={"X-Tracking-Session": new_sess},
        json={"slot_id": str(slots[1].slot_id), "confirm": True},
    )
    assert resch.status_code == 200
    db_session.expire_all()
    check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, allow_override=True)
    db_session.commit()
    rows = db_session.scalars(select(NotificationOutbox).where(NotificationOutbox.appointment_id == b1.appointment.appointment_id)).all()
    keys = {r.event_key: r.status for r in rows}
    assert keys[f"near_turn:{b1.appointment.appointment_id}:c1"] == "suppressed"
    assert f"near_turn:{b1.appointment.appointment_id}:c2" in keys

    # 4. Called patient cannot be rescheduled
    call_next_patient(db_session, hospital_id=hospital_id, doctor_id=doc.doctor_id)
    db_session.commit()
    resch_called = client.post(
        "/api/v1/tracking/me/reschedule",
        headers={"X-Tracking-Session": new_sess},
        json={"slot_id": str(slots[2].slot_id), "confirm": True},
    )
    assert resch_called.status_code == 409

    # 5. Voice session redacts sensitive values in persisted turns
    vs = client.post("/api/v1/voice/sessions", json={"language": "en-IN", "consent_acknowledged": True}).json()
    v_hdr = {"X-Voice-Session": vs["session_token"]}
    for phrase in ["I want to book an appointment", "I have fever", "Ravi Shah", "30", "9876530009", "1", "1", "Yes confirm"]:
        client.post("/api/v1/voice/turns", headers=v_hdr, json={"text": phrase, "language": "en-IN"})
    client.post("/api/v1/voice/turns", headers=v_hdr, json={"text": "yes", "language": "en-IN"})
    client.post("/api/v1/voice/turns", headers=v_hdr, json={"text": "ravi.shah@example.com", "language": "en-IN"})
    db_session.expire_all()
    saved_vs = db_session.scalar(select(VoiceConversationSession).order_by(VoiceConversationSession.created_at.desc()).limit(1))
    turns_blob = str(saved_vs.turns)
    assert "ravi.shah@example.com" not in turns_blob
    assert "[REDACTED_EMAIL]" in turns_blob
    assert "pending_email" not in (saved_vs.booking_state or {})
    assert "tracking_secret" not in (saved_vs.booking_state or {})


def test_phase3_doctor_auth_reconciliation_encounter_versioning_and_rbac(
    client: TestClient, db_session: Session, create_staff_context
) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    rec_cookies, rec_headers = create_staff_context(StaffRole.RECEPTIONIST.value)
    dept_id, doc1, slots1 = _seed_doc_and_slots(db_session, hospital_id=hospital_id, name="Dr. Alpha", count=3)
    _, doc2, _ = _seed_doc_and_slots(db_session, hospital_id=hospital_id, name="Dr. Beta", count=1)

    _u1, doc1_cookies, doc1_headers = _create_doctor_user_and_login(
        client, db_session, hospital_id=hospital_id, doctor_id=doc1.doctor_id, email="doc1@example.com"
    )
    _u2, doc2_cookies, doc2_headers = _create_doctor_user_and_login(
        client, db_session, hospital_id=hospital_id, doctor_id=doc2.doctor_id, email="doc2@example.com"
    )

    # Receptionist CANNOT access doctor clinical workspace
    assert client.get("/api/v1/doctor/dashboard", headers=rec_headers, cookies=rec_cookies).status_code == 403

    # Provisional unverified voice patient -> verify & assign MRN -> start consultation -> save -> finalize -> amend
    prov = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Meera Desai",
        full_name_key="meera desai",
        date_of_birth=None,
        reported_age_years=38,
        identity_verification_status="unverified_voice",
        gender="female",
        mobile_number="+919876540001",
        status="active",
    )
    db_session.add(prov)
    db_session.commit()

    b1 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hospital_id,
            patient_id=prov.patient_id,
            department_id=dept_id,
            doctor_id=doc1.doctor_id,
            slot_id=slots1[0].slot_id,
            scope="staff",
        )
    )
    check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, allow_override=True)
    db_session.commit()

    # Verify new patient identity (assigns SV-P-XXXXXX MRN)
    ver_resp = client.post(
        f"/api/v1/staff/patients/{prov.patient_id}/verify",
        headers=rec_headers,
        cookies=rec_cookies,
        json={},
    )
    assert ver_resp.status_code == 200
    mrn = ver_resp.json()["medical_record_number"]
    assert mrn.startswith("SV-P-")

    # Doctor 1 calls next & starts consultation (idempotent)
    assert client.post("/api/v1/doctor/queue/call-next", headers=doc1_headers, cookies=doc1_cookies).status_code == 200
    s1 = client.post(f"/api/v1/doctor/appointments/{b1.appointment.appointment_id}/start", headers=doc1_headers, cookies=doc1_cookies)
    s2 = client.post(f"/api/v1/doctor/appointments/{b1.appointment.appointment_id}/start", headers=doc1_headers, cookies=doc1_cookies)
    assert s1.status_code == 200 and s2.status_code == 200
    enc_id = s1.json()["encounter_id"]
    assert enc_id == s2.json()["encounter_id"]

    # Doctor 2 CANNOT access Doctor 1's encounter
    assert client.get(f"/api/v1/doctor/encounters/{enc_id}", headers=doc2_headers, cookies=doc2_cookies).status_code == 403

    # Generic queue control CANNOT bypass active clinical encounter
    bypass = client.patch(
        f"/api/v1/staff/queue/{b1.queue_entry.queue_entry_id}",
        headers=rec_headers,
        cookies=rec_cookies,
        json={"status": "completed"},
    )
    assert bypass.status_code == 409
    assert bypass.json()["detail"]["code"] == "ENCOUNTER_NOT_FINALIZED"

    # Save draft with optimistic concurrency + stale version check
    d1 = client.patch(
        f"/api/v1/doctor/encounters/{enc_id}/draft",
        headers=doc1_headers,
        cookies=doc1_cookies,
        json={"expected_version": 1, "chief_complaint": "Persistent cough", "assessment": "Viral bronchitis"},
    )
    assert d1.status_code == 200
    assert d1.json()["record_version"] == 2

    stale = client.patch(
        f"/api/v1/doctor/encounters/{enc_id}/draft",
        headers=doc1_headers,
        cookies=doc1_cookies,
        json={"expected_version": 1, "chief_complaint": "Stale overwrite"},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "VERSION_CONFLICT"

    # Vitals + BMI
    vt = client.post(
        f"/api/v1/doctor/encounters/{enc_id}/vitals",
        headers=doc1_headers,
        cookies=doc1_cookies,
        json={"systolic_bp_mmhg": 118, "diastolic_bp_mmhg": 76, "height_cm": 160.0, "weight_kg": 64.0},
    )
    assert vt.status_code == 201
    assert vt.json()["bmi_kg_m2"] == 25.0

    # Finalize with follow-up
    fin = client.post(
        f"/api/v1/doctor/encounters/{enc_id}/finalize",
        headers=doc1_headers,
        cookies=doc1_cookies,
        json={
            "expected_version": 2,
            "confirm": True,
            "follow_up": {"recommended": True, "interval_label": "2 weeks", "reason": "Symptom review"},
        },
    )
    assert fin.status_code == 200
    assert fin.json()["status"] == "finalized"

    # Direct draft save on finalized encounter is rejected; amendment preserves v1 and adds v2
    assert (
        client.patch(
            f"/api/v1/doctor/encounters/{enc_id}/draft",
            headers=doc1_headers,
            cookies=doc1_cookies,
            json={"expected_version": 3, "assessment": "Overwrite"},
        ).status_code
        == 409
    )
    amd = client.post(
        f"/api/v1/doctor/encounters/{enc_id}/amend",
        headers=doc1_headers,
        cookies=doc1_cookies,
        json={"amendment_reason": "Added chest auscultation note", "examination_findings": "Clear bilaterally"},
    )
    assert amd.status_code == 200
    assert amd.json()["version_number"] == 2
    assert db_session.scalar(select(func.count()).select_from(ClinicalNoteVersion).where(ClinicalNoteVersion.encounter_id == UUID(enc_id))) == 2

    # Returning provisional registration -> link to canonical patient -> Visit 2 preserves Visit 1!
    dup_prov = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Meera Desai",
        full_name_key="meera desai",
        date_of_birth=None,
        reported_age_years=38,
        identity_verification_status="unverified_voice",
        gender="female",
        mobile_number="+919876540001",
        status="active",
    )
    db_session.add(dup_prov)
    db_session.commit()
    b2 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hospital_id,
            patient_id=dup_prov.patient_id,
            department_id=dept_id,
            doctor_id=doc1.doctor_id,
            slot_id=slots1[1].slot_id,
            scope="staff",
        )
    )
    cands = client.get(f"/api/v1/staff/patients/{dup_prov.patient_id}/reconciliation-candidates", headers=rec_headers, cookies=rec_cookies)
    assert cands.status_code == 200
    assert any(c["patient_id"] == str(prov.patient_id) for c in cands.json())

    linked = client.post(
        f"/api/v1/staff/patients/{dup_prov.patient_id}/link",
        headers=rec_headers,
        cookies=rec_cookies,
        json={"target_patient_id": str(prov.patient_id), "reason": "Confirmed returning patient"},
    )
    assert linked.status_code == 200
    assert linked.json()["canonical_patient_id"] == str(prov.patient_id)

    check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b2.appointment.appointment_id, allow_override=True)
    db_session.commit()
    s_visit2 = client.post(f"/api/v1/doctor/appointments/{b2.appointment.appointment_id}/start", headers=doc1_headers, cookies=doc1_cookies)
    assert s_visit2.status_code == 200

    mf = client.get(f"/api/v1/doctor/patients/{prov.patient_id}/medical-file", headers=doc1_headers, cookies=doc1_cookies)
    assert mf.status_code == 200
    assert len(mf.json()["encounters"]) == 2
    assert mf.json()["patient"]["is_returning_patient"] is True


def test_phase3_postgres_concurrency_and_explain_analyze() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL is not set.")

    from alembic import command
    from alembic.config import Config as AlembicConfig

    prev_db = os.environ.get("DATABASE_URL")
    prev_unpooled = os.environ.get("DATABASE_URL_UNPOOLED")
    os.environ["DATABASE_URL"] = pg_url
    os.environ["DATABASE_URL_UNPOOLED"] = pg_url
    get_settings.cache_clear()
    try:
        command.upgrade(AlembicConfig("alembic.ini"), "head")
    finally:
        if prev_db is not None:
            os.environ["DATABASE_URL"] = prev_db
        else:
            os.environ.pop("DATABASE_URL", None)
        if prev_unpooled is not None:
            os.environ["DATABASE_URL_UNPOOLED"] = prev_unpooled
        else:
            os.environ.pop("DATABASE_URL_UNPOOLED", None)
        get_settings.cache_clear()

    engine = create_engine(pg_url, pool_size=10, max_overflow=5, future=True)
    SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    hospital_id = get_settings().hospital_id

    with SessionMaker() as db:
        seed_demo_data(db)
        dept_id, doc, slots = _seed_doc_and_slots(db, hospital_id=hospital_id, name="Dr. PG3", count=2)
        p = Patient(
            patient_id=uuid4(),
            hospital_id=hospital_id,
            full_name="PG3 Patient",
            full_name_key="pg3 patient",
            date_of_birth=date(1985, 3, 15),
            identity_verification_status="verified",
            gender="male",
            mobile_number="+919876599001",
            status="active",
        )
        db.add(p)
        db.commit()
        b = asyncio.run(
            book_appointment_atomic(
                db,
                hospital_id=hospital_id,
                patient_id=p.patient_id,
                department_id=dept_id,
                doctor_id=doc.doctor_id,
                slot_id=slots[0].slot_id,
                scope="staff",
            )
        )
        check_in_queue_entry(db, hospital_id=hospital_id, appointment_id=b.appointment.appointment_id, allow_override=True)
        db.commit()
        target_doc_id = doc.doctor_id
        target_appt_id = b.appointment.appointment_id
        target_patient_id = p.patient_id
        q_date = get_hospital_local_date(db, hospital_id)

    # Simultaneous doctor & receptionist Call Next -> only 1 succeeds
    def _race_call(_i: int) -> str:
        with SessionMaker() as s:
            try:
                e = call_next_patient(s, hospital_id=hospital_id, queue_date=q_date, doctor_id=target_doc_id)
                s.commit()
                return e.token_number if e else "none"
            except Exception:
                s.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_race_call, range(6)))
    assert len([o for o in outcomes if o.startswith("A-")]) == 1

    # EXPLAIN ANALYZE on encounter lookup
    with SessionMaker() as db:
        plan = db.execute(
            text("EXPLAIN ANALYZE SELECT encounter_id, status FROM encounters WHERE hospital_id = :h AND patient_id = :p ORDER BY started_at DESC"),
            {"h": str(hospital_id), "p": str(target_patient_id)},
        ).fetchall()
        assert len(plan) >= 1

    engine.dispose()
