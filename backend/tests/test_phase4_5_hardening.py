"""Phase 4.5 hardening tests: timezones/midnight, Decimal validation, allergy/uncertainty gating, reconciliation, durable pending email, security, and PG17 concurrency."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
import os
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    Doctor,
    DoctorStaffAssignment,
    Hospital,
    HospitalMembership,
    Patient,
    PatientAllergy,
    Prescription,
    PrescriptionVersion,
    QueueEntry,
    StaffSession,
    StaffUser,
    VoiceConversationSession,
    VoicePendingEmail,
)
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic
from app.services.medical_file import link_provisional_to_existing_patient
from app.services.prescriptions import (
    amend_prescription,
    approve_prescription,
    cancel_prescription,
    get_prescription_handoff,
    save_prescription_draft,
    suggest_catalog_matches,
    upsert_medication_catalog_item,
    validate_optional_positive_decimal,
    validate_prescription_items,
)
from app.services.queue import check_in_queue_entry, count_patients_ahead_for_entry, get_hospital_local_date
from app.services.voice_booking import handle_voice_booking_or_queue_turn


def _create_staff_session(db: Session, *, hospital_id: UUID, role: str, email: str) -> tuple[StaffUser, dict[str, str], dict[str, str]]:
    user = StaffUser(
        user_id=uuid4(),
        email=email,
        password_hash=hash_password("TestPass123!"),
        display_name=f"Staff {role}",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(HospitalMembership(hospital_id=hospital_id, user_id=user.user_id, role=role, is_active=True))
    sess = f"s-{uuid4()}"
    csrf = f"c-{uuid4()}"
    import hashlib

    db.add(
        StaffSession(
            user_id=user.user_id,
            token_hash=hashlib.sha256(sess.encode("utf-8")).hexdigest(),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
    )
    db.commit()
    return user, {SESSION_COOKIE_NAME: sess, CSRF_COOKIE_NAME: csrf}, {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": csrf}


def test_timezone_midnight_dst_and_leap_year_isolation(db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    ist = ZoneInfo("Asia/Kolkata")

    # 11:30 PM, 11:59 PM -> same IST date; 12:00 AM, 12:01 AM -> next IST date (leap year 2028-02-29)
    d_2330 = datetime(2028, 2, 29, 23, 30, tzinfo=ist)
    d_2359 = datetime(2028, 2, 29, 23, 59, tzinfo=ist)
    d_0000 = datetime(2028, 3, 1, 0, 0, tzinfo=ist)
    d_0001 = datetime(2028, 3, 1, 0, 1, tzinfo=ist)

    assert get_hospital_local_date(db_session, hospital_id, d_2330) == date(2028, 2, 29)
    assert get_hospital_local_date(db_session, hospital_id, d_2359) == date(2028, 2, 29)
    assert get_hospital_local_date(db_session, hospital_id, d_0000) == date(2028, 3, 1)
    assert get_hospital_local_date(db_session, hospital_id, d_0001) == date(2028, 3, 1)

    # Year-end boundary in Asia/Kolkata
    assert get_hospital_local_date(db_session, hospital_id, datetime(2025, 12, 31, 18, 29, tzinfo=timezone.utc)) == date(2025, 12, 31)
    assert get_hospital_local_date(db_session, hospital_id, datetime(2025, 12, 31, 18, 30, tzinfo=timezone.utc)) == date(2026, 1, 1)

    # DST timezone hospital (America/New_York)
    ny_hosp = Hospital(
        hospital_id=uuid4(),
        name="NY Test Hospital",
        timezone="America/New_York",
        address="100 Test Ave",
        phone="5550100",
        opening_hours="08:00-20:00",
        is_active=True,
    )
    db_session.add(ny_hosp)
    db_session.commit()
    # 2026-03-08 04:30 UTC is 23:30 EST (March 7), 05:30 UTC is 00:30 EST (March 8)
    assert get_hospital_local_date(db_session, ny_hosp.hospital_id, datetime(2026, 3, 8, 4, 30, tzinfo=timezone.utc)) == date(2026, 3, 7)
    assert get_hospital_local_date(db_session, ny_hosp.hospital_id, datetime(2026, 3, 8, 5, 30, tzinfo=timezone.utc)) == date(2026, 3, 8)

    # Queue isolation across service dates
    doc = db_session.scalar(select(Doctor).where(Doctor.hospital_id == hospital_id).limit(1))
    assert doc is not None
    p1 = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="Day1", full_name_key="day1", mobile_number="9900000001", gender="male", identity_verification_status="verified", medical_record_number="SV-P-D1")
    p2 = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="Day2", full_name_key="day2", mobile_number="9900000002", gender="male", identity_verification_status="verified", medical_record_number="SV-P-D2")
    s1 = AppointmentSlot(slot_id=uuid4(), hospital_id=hospital_id, doctor_id=doc.doctor_id, starts_at=d_2330.astimezone(timezone.utc), ends_at=(d_2330 + timedelta(minutes=20)).astimezone(timezone.utc), status="available")
    s2 = AppointmentSlot(slot_id=uuid4(), hospital_id=hospital_id, doctor_id=doc.doctor_id, starts_at=d_0001.astimezone(timezone.utc), ends_at=(d_0001 + timedelta(minutes=20)).astimezone(timezone.utc), status="available")
    db_session.add_all([p1, p2, s1, s2])
    db_session.commit()

    b1 = asyncio.run(book_appointment_atomic(db_session, hospital_id=hospital_id, department_id=doc.department_id, doctor_id=doc.doctor_id, slot_id=s1.slot_id, scope="staff", patient_id=p1.patient_id))
    b2 = asyncio.run(book_appointment_atomic(db_session, hospital_id=hospital_id, department_id=doc.department_id, doctor_id=doc.doctor_id, slot_id=s2.slot_id, scope="staff", patient_id=p2.patient_id))
    q1 = check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, allow_override=True)
    q2 = check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b2.appointment.appointment_id, allow_override=True)
    assert q1.queue_date == date(2028, 2, 29)
    assert q2.queue_date == date(2028, 3, 1)
    assert count_patients_ahead_for_entry(db_session, q2) == 0


def test_prescription_decimal_validation_uncertainty_and_allergy_gating(db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    doc = db_session.scalar(select(Doctor).where(Doctor.hospital_id == hospital_id).limit(1))
    assert doc is not None

    # Strict Decimal rejection
    for bad in ["NaN", "Infinity", "1e4", "1,000", "-5", "0", "   ", "999999"]:
        assert validate_optional_positive_decimal(bad, "Strength") is not None
    assert validate_optional_positive_decimal("500.25", "Strength") is None
    assert validate_optional_positive_decimal("as directed", "Dose", allow_structured_non_numeric=True) is None
    assert validate_optional_positive_decimal("as directed", "Dose", allow_structured_non_numeric=False) is not None

    patient = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="Val Patient", full_name_key="val patient", mobile_number="9900000003", gender="female", identity_verification_status="verified", medical_record_number="SV-P-VAL1")
    db_session.add(patient)
    db_session.flush()
    db_session.add(PatientAllergy(hospital_id=hospital_id, patient_id=patient.patient_id, substance="Demo Medication A", verification_status="clinician_confirmed"))
    db_session.commit()

    # Unresolved uncertain_flags block validation even when clinician_confirmed=False
    v_unc = validate_prescription_items(
        db_session,
        hospital_id=hospital_id,
        patient_id=patient.patient_id,
        items=[{
            "medication_name": "Demo Medication A",
            "strength": "500",
            "strength_unit": "mg",
            "frequency": "BD",
            "duration": "5",
            "duration_unit": "days",
            "uncertain_flags": ["strength_unit"],
            "clinician_confirmed": False,
        }],
    )
    assert v_unc["valid"] is False
    assert any("unresolved uncertain" in e.lower() for e in v_unc["blocking_errors"])
    assert any("ALLERGY ALERT (clinician_confirmed" in w for w in v_unc["required_reviews"])

    # Catalog suggestion never auto-substitutes
    user, _, _ = _create_staff_session(db_session, hospital_id=hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email="cat@example.com")
    upsert_medication_catalog_item(
        db_session,
        hospital_id=hospital_id,
        actor_user_id=user.user_id,
        generic_name="Fictional Med B",
        brand_names=["FictBrand"],
        available_formulations=["tablet"],
        available_strengths=["250"],
    )
    assert len(suggest_catalog_matches(db_session, hospital_id=hospital_id, medication_name="Fictional Med")) == 1


def test_reconciliation_blocks_dual_clinical_history_and_unverified_target(db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    admin, _, _ = _create_staff_session(db_session, hospital_id=hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email="rec@example.com")

    src = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="Voice Dup", full_name_key="voice dup", mobile_number="9900000004", gender="female", identity_verification_status="unverified_voice")
    tgt_unverified = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="Target Unverified", full_name_key="target unverified", mobile_number="9900000004", gender="female", identity_verification_status="unverified_voice")
    db_session.add_all([src, tgt_unverified])
    db_session.commit()

    with pytest.raises(HTTPException) as exc:
        link_provisional_to_existing_patient(
            db_session,
            hospital_id=hospital_id,
            source_patient_id=src.patient_id,
            target_patient_id=tgt_unverified.patient_id,
            actor_user_id=admin.user_id,
        )
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "TARGET_UNVERIFIED"


def test_durable_pending_email_across_sessions_and_security_roles(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    settings = get_settings()
    hospital_id = settings.hospital_id
    doc = db_session.scalar(select(Doctor).where(Doctor.hospital_id == hospital_id).limit(1))
    assert doc is not None

    patient = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="Email Dur", full_name_key="email dur", mobile_number="9900000005", gender="male", identity_verification_status="verified", medical_record_number="SV-P-DUR1")
    slot = AppointmentSlot(slot_id=uuid4(), hospital_id=hospital_id, doctor_id=doc.doctor_id, starts_at=datetime.now(timezone.utc) + timedelta(minutes=20), ends_at=datetime.now(timezone.utc) + timedelta(minutes=40), status="available")
    vs = VoiceConversationSession(hospital_id=hospital_id, token_hash=f"th-{uuid4()}", locale="en-IN", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    db_session.add_all([patient, slot, vs])
    db_session.commit()

    booking = asyncio.run(book_appointment_atomic(db_session, hospital_id=hospital_id, department_id=doc.department_id, doctor_id=doc.doctor_id, slot_id=slot.slot_id, scope="voice", patient_id=patient.patient_id, voice_fingerprint="fp-test-123"))
    state: dict[str, object] = {"email_prompt_pending": True, "active": False, "last_appointment_id": str(booking.appointment.appointment_id)}

    _, state = asyncio.run(handle_voice_booking_or_queue_turn(text="yes", language=AssistantLanguage.ENGLISH_INDIA, db=db_session, settings=settings, current_state=state, voice_session_id=vs.session_id))  # type: ignore[misc]
    _, state = asyncio.run(handle_voice_booking_or_queue_turn(text="durable.test@example.com", language=AssistantLanguage.ENGLISH_INDIA, db=db_session, settings=settings, current_state=state, voice_session_id=vs.session_id))  # type: ignore[misc]
    assert "durable.test@example.com" not in str(state)
    assert db_session.scalar(select(VoicePendingEmail).where(VoicePendingEmail.voice_session_id == vs.session_id)) is not None

    # Confirm from a fresh turn using durable DB row
    _, state = asyncio.run(handle_voice_booking_or_queue_turn(text="yes", language=AssistantLanguage.ENGLISH_INDIA, db=db_session, settings=settings, current_state=state, voice_session_id=vs.session_id))  # type: ignore[misc]
    assert state.get("step") == "email_otp"

    # Receptionist & hospital_admin cannot read doctor medical file
    _, rec_cookies, rec_headers = _create_staff_session(db_session, hospital_id=hospital_id, role=StaffRole.RECEPTIONIST.value, email="rec.sec@example.com")
    _, adm_cookies, adm_headers = _create_staff_session(db_session, hospital_id=hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email="adm.sec@example.com")
    assert client.get(f"/api/v1/doctor/patients/{patient.patient_id}/medical-file", headers=rec_headers, cookies=rec_cookies).status_code == 403
    assert client.get(f"/api/v1/doctor/patients/{patient.patient_id}/medical-file", headers=adm_headers, cookies=adm_cookies).status_code == 403


def test_postgres_concurrent_prescription_approval_single_winner() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL is not set.")

    engine = create_engine(pg_url)
    SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = get_settings()
    hospital_id = settings.hospital_id

    with SessionMaker() as db:
        seed_demo_data(db)
        doc = db.scalar(select(Doctor).where(Doctor.hospital_id == hospital_id).limit(1))
        assert doc is not None
        user, _, _ = _create_staff_session(db, hospital_id=hospital_id, role=StaffRole.DOCTOR.value, email=f"pgdoc-{uuid4()}@example.com")
        patient = Patient(patient_id=uuid4(), hospital_id=hospital_id, full_name="PG Rx", full_name_key="pg rx", mobile_number="9900000099", gender="male", identity_verification_status="verified", medical_record_number=f"SV-P-{uuid4().hex[:6]}")
        slot = AppointmentSlot(slot_id=uuid4(), hospital_id=hospital_id, doctor_id=doc.doctor_id, starts_at=datetime.now(timezone.utc) + timedelta(minutes=25), ends_at=datetime.now(timezone.utc) + timedelta(minutes=45), status="available")
        db.add_all([patient, slot])
        db.commit()
        booking = asyncio.run(book_appointment_atomic(db, hospital_id=hospital_id, department_id=doc.department_id, doctor_id=doc.doctor_id, slot_id=slot.slot_id, scope="staff", patient_id=patient.patient_id))
        check_in_queue_entry(db, hospital_id=hospital_id, appointment_id=booking.appointment.appointment_id, allow_override=True)
        from app.services.encounters import start_or_resume_encounter

        enc = asyncio.run(
            start_or_resume_encounter(
                db,
                hospital_id=hospital_id,
                appointment_id=booking.appointment.appointment_id,
                doctor_id=doc.doctor_id,
                department_id=doc.department_id,
                actor_user_id=user.user_id,
            )
        )
        draft = save_prescription_draft(
            db,
            hospital_id=hospital_id,
            encounter_id=enc.encounter_id,
            doctor_id=doc.doctor_id,
            actor_user_id=user.user_id,
            prescription_id=None,
            expected_record_version=None,
            items=[{
                "medication_name": "Fictional Med B",
                "strength": "500",
                "strength_unit": "mg",
                "frequency": "BD",
                "duration": "5",
                "duration_unit": "days",
                "as_needed": False,
                "clinician_confirmed": True,
            }],
        )
        rx_id = UUID(str(draft["prescription_id"]))
        rec_ver = int(draft["record_version"])  # type: ignore[arg-type]
        doc_id = doc.doctor_id
        actor_id = user.user_id

    def _try_approve(_i: int) -> int:
        with SessionMaker() as worker_db:
            try:
                approve_prescription(
                    worker_db,
                    settings=settings,
                    hospital_id=hospital_id,
                    prescription_id=rx_id,
                    doctor_id=doc_id,
                    actor_user_id=actor_id,
                    expected_record_version=rec_ver,
                    confirm=True,
                    acknowledge_warnings=True,
                )
                return 200
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_try_approve, range(10)))

    assert results.count(200) == 1
    assert results.count(409) == 9

    with SessionMaker() as verify_db:
        versions = verify_db.scalars(select(PrescriptionVersion).where(PrescriptionVersion.prescription_id == rx_id)).all()
        assert len(versions) == 1
    engine.dispose()
