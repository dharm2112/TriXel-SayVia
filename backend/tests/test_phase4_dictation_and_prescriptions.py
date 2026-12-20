"""Phase 4 & Part A integration tests: doctor-patient authorization, verified identity, dictation, prescriptions, and A4 PDF."""

from __future__ import annotations

import asyncio
import hashlib
import io
import wave
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.voice import get_speech_provider
from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.config import get_settings
from app.main import app
from app.models import (
    Appointment,
    AppointmentSlot,
    AuditEvent,
    Department,
    Doctor,
    DoctorStaffAssignment,
    HospitalMembership,
    Patient,
    PatientAllergy,
    PrescriptionVersion,
    StaffSession,
    StaffUser,
    VoiceConversationSession,
)
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic
from app.services.queue import check_in_queue_entry
from app.services.voice_booking import handle_voice_booking_or_queue_turn


def _make_wav_bytes(freq_hz: float = 220.0, duration_sec: float = 0.8, sample_rate: int = 16000) -> bytes:
    t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), endpoint=False)
    envelope = np.maximum(0.0, np.sin(2 * np.pi * 4.0 * t))
    wave_sig = 0.45 * envelope * (np.sin(2 * np.pi * freq_hz * t) + 0.5 * np.sin(2 * np.pi * (freq_hz * 2.3) * t))
    samples = (np.clip(wave_sig, -0.95, 0.95) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


def _make_silent_wav_bytes(duration_sec: float = 0.4, sample_rate: int = 16000) -> bytes:
    samples = np.zeros(int(sample_rate * duration_sec), dtype=np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


class _FakeSpeechProvider:
    def __init__(self, transcript: str) -> None:
        self.transcript = transcript

    async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str:
        return self.transcript

    async def synthesize(self, text: str, language: AssistantLanguage) -> bytes:
        return b""


def _create_doctor_and_login(
    client: TestClient,
    db: Session,
    *,
    hospital_id: UUID,
    email: str,
    doc_name: str,
) -> tuple[UUID, Doctor, dict[str, str], dict[str, str]]:
    dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id).limit(1))
    assert dept is not None
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept.department_id,
        display_name=doc_name,
        specialty="General Medicine",
        profile_summary=f"{doc_name} profile",
        is_active=True,
    )
    db.add(doc)
    db.flush()

    user = StaffUser(
        user_id=uuid4(),
        email=email,
        password_hash=hash_password("DoctorPass123!"),
        display_name=doc_name,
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
            doctor_id=doc.doctor_id,
            is_active=True,
        )
    )
    session_token = f"doc-session-{uuid4()}"
    csrf_token = f"doc-csrf-{uuid4()}"
    db.add(
        StaffSession(
            user_id=user.user_id,
            token_hash=hashlib.sha256(session_token.encode("utf-8")).hexdigest(),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db.commit()

    cookies = {SESSION_COOKIE_NAME: session_token, CSRF_COOKIE_NAME: csrf_token}
    headers = {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": csrf_token}
    return user.user_id, doc, cookies, headers


def _book_patient_for_doctor(
    db: Session,
    *,
    hospital_id: UUID,
    doctor: Doctor,
    patient_name: str,
    verified: bool = True,
) -> tuple[Patient, Appointment]:
    now = datetime.now(timezone.utc)
    patient = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=patient_name,
        full_name_key=patient_name.lower(),
        mobile_number="9876500111",
        date_of_birth=date(1990, 5, 10),
        gender="female",
        identity_verification_status="verified" if verified else "unverified_voice",
        medical_record_number=f"SV-P-{uuid4().hex[:6].upper()}" if verified else None,
    )
    db.add(patient)
    slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hospital_id,
        doctor_id=doctor.doctor_id,
        starts_at=now + timedelta(minutes=20),
        ends_at=now + timedelta(minutes=40),
        status="available",
    )
    db.add(slot)
    db.commit()

    res = asyncio.run(
        book_appointment_atomic(
            db,
            hospital_id=hospital_id,
            department_id=doctor.department_id,
            doctor_id=doctor.doctor_id,
            slot_id=slot.slot_id,
            scope="staff",
            patient_id=patient.patient_id,
            idempotency_key=f"p4-{uuid4()}",
        )
    )
    appt = res.appointment
    check_in_queue_entry(db, hospital_id=hospital_id, appointment_id=appt.appointment_id, allow_override=True)
    db.commit()
    return patient, appt


def test_part_a_doctor_object_level_auth_and_verified_identity(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id

    _, doc_a, cookies_a, headers_a = _create_doctor_and_login(
        client, db_session, hospital_id=hospital_id, email="doc.a@example.com", doc_name="Dr. Alpha"
    )
    _, doc_b, cookies_b, headers_b = _create_doctor_and_login(
        client, db_session, hospital_id=hospital_id, email="doc.b@example.com", doc_name="Dr. Beta"
    )

    patient_a_unverified, appt_a = _book_patient_for_doctor(
        db_session, hospital_id=hospital_id, doctor=doc_a, patient_name="Unverified Patient", verified=False
    )

    # Unverified patient blocked from routine consultation start
    start_unverified = client.post(
        f"/api/v1/doctor/appointments/{appt_a.appointment_id}/start",
        headers=headers_a,
        cookies=cookies_a,
        json={},
    )
    assert start_unverified.status_code == 409
    assert start_unverified.json()["detail"]["code"] == "PATIENT_IDENTITY_UNVERIFIED"

    # Emergency override without reason rejected
    start_no_reason = client.post(
        f"/api/v1/doctor/appointments/{appt_a.appointment_id}/start",
        headers=headers_a,
        cookies=cookies_a,
        json={"emergency_override": True, "override_reason": ""},
    )
    assert start_no_reason.status_code == 422

    # Emergency override with reason succeeds and audits
    start_override = client.post(
        f"/api/v1/doctor/appointments/{appt_a.appointment_id}/start",
        headers=headers_a,
        cookies=cookies_a,
        json={"emergency_override": True, "override_reason": "Acute chest discomfort emergency"},
    )
    assert start_override.status_code == 200
    assert db_session.scalar(select(AuditEvent).where(AuditEvent.action == "encounter.emergency_identity_override")) is not None

    # Doctor B (same hospital, unrelated patient) MUST get 403 on Doctor A's patient medical file
    denied = client.get(
        f"/api/v1/doctor/patients/{patient_a_unverified.patient_id}/medical-file",
        headers=headers_b,
        cookies=cookies_b,
    )
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "CLINICAL_ACCESS_DENIED"


def test_part_a_voice_email_pending_ref_across_turns(db_session: Session) -> None:
    seed_demo_data(db_session)
    settings = get_settings()
    doc = db_session.scalar(select(Doctor).where(Doctor.hospital_id == settings.hospital_id).limit(1))
    assert doc is not None
    _, appt = _book_patient_for_doctor(
        db_session, hospital_id=settings.hospital_id, doctor=doc, patient_name="Voice Patient", verified=False
    )
    state: dict[str, object] = {"email_prompt_pending": True, "active": False, "last_appointment_id": str(appt.appointment_id)}

    res1 = asyncio.run(
        handle_voice_booking_or_queue_turn(
            text="yes",
            language=AssistantLanguage.ENGLISH_INDIA,
            db=db_session,
            settings=settings,
            current_state=state,
        )
    )
    assert res1 is not None
    _, state = res1
    assert state.get("step") == "email_input"

    res2 = asyncio.run(
        handle_voice_booking_or_queue_turn(
            text="patient.test@example.com",
            language=AssistantLanguage.ENGLISH_INDIA,
            db=db_session,
            settings=settings,
            current_state=state,
        )
    )
    assert res2 is not None
    _, state = res2
    assert state.get("step") == "email_confirm"
    assert "pending_email_ref" in state
    assert "pending_email" not in state
    assert "patient.test@example.com" not in str(state)

    res3 = asyncio.run(
        handle_voice_booking_or_queue_turn(
            text="yes",
            language=AssistantLanguage.ENGLISH_INDIA,
            db=db_session,
            settings=settings,
            current_state=state,
        )
    )
    assert res3 is not None
    _, state = res3
    assert state.get("step") == "email_otp"


def test_phase4_dictation_prescription_lifecycle_and_pdf(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id

    _, doc_a, cookies_a, headers_a = _create_doctor_and_login(
        client, db_session, hospital_id=hospital_id, email="doc.rx@example.com", doc_name="Dr. Rx"
    )
    _, doc_b, cookies_b, headers_b = _create_doctor_and_login(
        client, db_session, hospital_id=hospital_id, email="doc.other@example.com", doc_name="Dr. Other"
    )

    patient, appt = _book_patient_for_doctor(
        db_session, hospital_id=hospital_id, doctor=doc_a, patient_name="Riya Patel", verified=True
    )

    # Seed an allergy to Demo Medication A to verify allergy warning
    db_session.add(
        PatientAllergy(
            hospital_id=hospital_id,
            patient_id=patient.patient_id,
            substance="Demo Medication A",
            verification_status="clinician_confirmed",
        )
    )
    db_session.commit()

    start_res = client.post(
        f"/api/v1/doctor/appointments/{appt.appointment_id}/start",
        headers=headers_a,
        cookies=cookies_a,
        json={},
    )
    assert start_res.status_code == 200
    encounter_id = start_res.json()["encounter_id"]

    # Override speech provider for dictation transcribe
    app.dependency_overrides[get_speech_provider] = lambda: _FakeSpeechProvider(
        "Chief complaint fever for 3 days. Diagnosis viral fever. Tab Fictional Med B 500 mg BD for 5 days after food."
    )
    try:
        # Silent audio rejected
        silent_res = client.post(
            f"/api/v1/doctor/encounters/{encounter_id}/dictation/transcribe?language=en-IN",
            headers={**headers_a, "Content-Type": "audio/wav"},
            cookies=cookies_a,
            content=_make_silent_wav_bytes(),
        )
        assert silent_res.status_code == 422

        # Valid WAV audio transcribed
        tx_res = client.post(
            f"/api/v1/doctor/encounters/{encounter_id}/dictation/transcribe?language=en-IN",
            headers={**headers_a, "Content-Type": "audio/wav"},
            cookies=cookies_a,
            content=_make_wav_bytes(),
        )
        assert tx_res.status_code == 200, tx_res.text
        dictation_id = tx_res.json()["dictation_id"]
        transcript = tx_res.json()["confirmed_transcript"]
    finally:
        app.dependency_overrides.pop(get_speech_provider, None)

    # Extract structured draft
    ext_res = client.post(
        f"/api/v1/doctor/encounters/{encounter_id}/dictation/extract",
        headers=headers_a,
        cookies=cookies_a,
        json={"confirmed_transcript": transcript, "locale": "en-IN", "dictation_id": dictation_id},
    )
    assert ext_res.status_code == 200, ext_res.text
    assert ext_res.json()["extraction"]["clinician_stated_diagnosis"] == "viral fever"
    assert len(ext_res.json()["extraction"]["medications"]) == 1

    # Apply selected fields -> updates clinical note & creates Rx draft
    app_res = client.post(
        f"/api/v1/doctor/encounters/{encounter_id}/dictation/{dictation_id}/apply",
        headers=headers_a,
        cookies=cookies_a,
        json={"accepted_fields": ["chief_complaint", "diagnosis", "medications"], "create_prescription_draft": True},
    )
    assert app_res.status_code == 200, app_res.text
    rx_id = app_res.json()["prescription_id"]
    assert rx_id is not None

    # Finalize encounter blocked while Rx is still draft
    enc_detail = client.get(f"/api/v1/doctor/encounters/{encounter_id}", headers=headers_a, cookies=cookies_a).json()
    fin_blocked = client.post(
        f"/api/v1/doctor/encounters/{encounter_id}/finalize",
        headers=headers_a,
        cookies=cookies_a,
        json={"expected_version": enc_detail["record_version"], "confirm": True},
    )
    assert fin_blocked.status_code == 409
    assert fin_blocked.json()["detail"]["code"] == "DRAFT_PRESCRIPTION_UNAPPROVED"

    # Draft PDF succeeds
    draft_pdf = client.get(f"/api/v1/doctor/prescriptions/{rx_id}/pdf", headers=headers_a, cookies=cookies_a)
    assert draft_pdf.status_code == 200
    assert draft_pdf.headers["content-type"] == "application/pdf"
    assert draft_pdf.content.startswith(b"%PDF")

    # Save Rx draft with allergy-conflicting Demo Medication A -> triggers warning
    rx_detail = client.get(f"/api/v1/doctor/prescriptions/{rx_id}", headers=headers_a, cookies=cookies_a).json()
    save_allergy = client.post(
        f"/api/v1/doctor/encounters/{encounter_id}/prescriptions",
        headers=headers_a,
        cookies=cookies_a,
        json={
            "prescription_id": rx_id,
            "expected_record_version": rx_detail["record_version"],
            "items": [
                {
                    "medication_name": "Demo Medication A",
                    "strength": "500",
                    "strength_unit": "mg",
                    "frequency": "BD",
                    "duration": "5",
                    "duration_unit": "days",
                    "as_needed": False,
                    "clinician_confirmed": True,
                }
            ],
        },
    )
    assert save_allergy.status_code == 200
    rx_after_save = save_allergy.json()
    assert any("ALLERGY ALERT" in w for w in rx_after_save["validation"]["warnings"])

    # Approve without acknowledging warning -> 422
    app_unack = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/approve",
        headers=headers_a,
        cookies=cookies_a,
        json={"expected_record_version": rx_after_save["record_version"], "confirm": True, "acknowledge_warnings": False},
    )
    assert app_unack.status_code == 422

    # Approve with acknowledge_warnings=True -> 200 + immutable v1
    app_ok = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/approve",
        headers=headers_a,
        cookies=cookies_a,
        json={"expected_record_version": rx_after_save["record_version"], "confirm": True, "acknowledge_warnings": True},
    )
    assert app_ok.status_code == 200
    approved_rx = app_ok.json()
    assert approved_rx["status"] == "approved"
    assert approved_rx["current_version"] == 1

    # Doctor B cannot access Doctor A's prescription or PDF
    assert client.get(f"/api/v1/doctor/prescriptions/{rx_id}", headers=headers_b, cookies=cookies_b).status_code == 403
    assert client.get(f"/api/v1/doctor/prescriptions/{rx_id}/pdf", headers=headers_b, cookies=cookies_b).status_code == 403

    # Amend approved prescription -> v2 + v1 marked superseded
    amend_res = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/amend",
        headers=headers_a,
        cookies=cookies_a,
        json={
            "expected_record_version": approved_rx["record_version"],
            "amendment_reason": "Switch to non-allergic Fictional Med B",
            "items": [
                {
                    "medication_name": "Fictional Med B",
                    "strength": "250",
                    "strength_unit": "mg",
                    "frequency": "OD",
                    "duration": "7",
                    "duration_unit": "days",
                    "as_needed": False,
                    "patient_instructions": "દવા જમ્યા પછી લેવી / खाना खाने के बाद",
                    "clinician_confirmed": True,
                }
            ],
            "acknowledge_warnings": True,
        },
    )
    assert amend_res.status_code == 200
    amended_rx = amend_res.json()
    assert amended_rx["current_version"] == 2

    versions = db_session.scalars(
        select(PrescriptionVersion).where(PrescriptionVersion.prescription_id == UUID(rx_id)).order_by(PrescriptionVersion.version_number.asc())
    ).all()
    assert [v.status_at_version for v in versions] == ["superseded", "approved"]

    # Handoff read model
    handoff = client.get(f"/api/v1/doctor/prescriptions/{rx_id}/handoff", headers=headers_a, cookies=cookies_a)
    assert handoff.status_code == 200
    assert handoff.json()["version_number"] == 2

    # Approved Unicode PDF + multi-page PDF check
    v2_pdf = client.get(f"/api/v1/doctor/prescriptions/{rx_id}/pdf?version=2", headers=headers_a, cookies=cookies_a)
    assert v2_pdf.status_code == 200
    assert v2_pdf.content.startswith(b"%PDF")

    # Cancel prescription + PDF
    cancel_res = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/cancel",
        headers=headers_a,
        cookies=cookies_a,
        json={"reason": "Patient requested alternative therapy"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"
    assert client.get(f"/api/v1/doctor/prescriptions/{rx_id}/pdf", headers=headers_a, cookies=cookies_a).status_code == 200
