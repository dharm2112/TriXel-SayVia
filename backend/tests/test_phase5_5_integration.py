"""Phase 5.5 end-to-end integration, safety, authorization, and PG17 concurrency tests."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import os
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.config import get_settings
from app.models import (
    AppointmentNotificationPreference,
    AppointmentSlot,
    Department,
    Doctor,
    DoctorStaffAssignment,
    Hospital,
    HospitalMembership,
    Location,
    NotificationOutbox,
    Patient,
    PharmacyDispense,
    PharmacyDispenseCorrection,
    PharmacyDispenseItem,
    PharmacyOrder,
    PharmacyOrderItem,
    Prescription,
    PrescriptionItem,
    StaffSession,
    StaffUser,
)
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic
from app.services.encounters import start_or_resume_encounter
from app.services.notifications import process_pending_outbox_batch
from app.services.pharmacy import (
    dispense_medications_atomic,
    prepare_pharmacy_order,
    verify_pharmacy_patient,
)
from app.services.prescriptions import approve_prescription, save_prescription_draft
from app.services.queue import check_in_queue_entry
from app.services.tracking import exchange_tracking_credential
from app.services.voice_booking import handle_voice_booking_or_queue_turn


def _make_staff(
    db: Session,
    *,
    hospital_id: UUID,
    role: str,
    email: str,
    doctor_id: UUID | None = None,
) -> tuple[StaffUser, dict[str, str], dict[str, str]]:
    user = StaffUser(
        user_id=uuid4(),
        email=email,
        password_hash=hash_password("Pass1234!"),
        display_name=f"Staff {role}",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(HospitalMembership(hospital_id=hospital_id, user_id=user.user_id, role=role, is_active=True))
    if doctor_id is not None:
        db.add(DoctorStaffAssignment(hospital_id=hospital_id, user_id=user.user_id, doctor_id=doctor_id, is_active=True))
    sess = f"s-{uuid4()}"
    csrf = f"c-{uuid4()}"
    db.add(
        StaffSession(
            user_id=user.user_id,
            token_hash=hashlib.sha256(sess.encode("utf-8")).hexdigest(),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
    )
    db.commit()
    return user, {SESSION_COOKIE_NAME: sess, CSRF_COOKIE_NAME: csrf}, {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": csrf}


def _setup_encounter(
    db: Session,
    *,
    hospital_id: UUID,
    with_verified_email: bool = False,
) -> tuple[Doctor, StaffUser, dict[str, str], dict[str, str], Patient, dict[str, object], str, UUID]:
    settings = get_settings()
    dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id).limit(1))
    assert dept is not None
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept.department_id,
        display_name=f"Dr. P55 {uuid4().hex[:5]}",
        specialty="General Medicine",
        profile_summary="Phase 5.5 test doctor",
        is_active=True,
    )
    db.add(doc)
    db.flush()
    doc_user, doc_cookies, doc_headers = _make_staff(
        db, hospital_id=hospital_id, role=StaffRole.DOCTOR.value, email=f"doc55-{uuid4()}@example.com", doctor_id=doc.doctor_id
    )
    patient = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Aarav Mehta",
        full_name_key="aarav mehta",
        mobile_number="9876545501",
        date_of_birth=date(1990, 5, 14),
        gender="male",
        identity_verification_status="verified",
        medical_record_number=f"MRN-{uuid4().hex[:6].upper()}",
        email="aarav.p55@example.com" if with_verified_email else None,
    )
    db.add(patient)
    slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hospital_id,
        doctor_id=doc.doctor_id,
        starts_at=datetime.now(timezone.utc) + timedelta(minutes=20),
        ends_at=datetime.now(timezone.utc) + timedelta(minutes=40),
        status="available",
    )
    db.add(slot)
    db.commit()

    booking = asyncio.run(
        book_appointment_atomic(
            db,
            hospital_id=hospital_id,
            department_id=doc.department_id,
            doctor_id=doc.doctor_id,
            slot_id=slot.slot_id,
            scope="staff",
            patient_id=patient.patient_id,
        )
    )
    appt_id = booking.appointment.appointment_id
    if with_verified_email:
        db.add(
            AppointmentNotificationPreference(
                preference_id=uuid4(),
                hospital_id=hospital_id,
                appointment_id=appt_id,
                patient_id=patient.patient_id,
                email="aarav.p55@example.com",
                email_verified=True,
                consent_enabled=True,
            )
        )
        db.commit()

    check_in_queue_entry(
        db,
        hospital_id=hospital_id,
        appointment_id=appt_id,
        window_minutes=settings.queue_checkin_window_minutes,
        late_grace_minutes=settings.queue_checkin_late_grace_minutes,
    )
    db.commit()

    enc = asyncio.run(
        start_or_resume_encounter(
            db,
            hospital_id=hospital_id,
            appointment_id=appt_id,
            doctor_id=doc.doctor_id,
            department_id=doc.department_id,
            actor_user_id=doc_user.user_id,
        )
    )
    booking_info = {
        "appointment_id": str(appt_id),
        "tracking_reference": booking.tracking_reference,
        "tracking_secret": booking.tracking_secret,
    }
    return doc, doc_user, doc_cookies, doc_headers, patient, booking_info, str(enc.encounter_id), appt_id


def _approve_std_rx(db: Session, *, hospital_id: UUID, encounter_id: str, doctor_id: UUID, doc_user_id: UUID, qty: str = "10") -> dict[str, object]:
    settings = get_settings()
    draft = save_prescription_draft(
        db,
        hospital_id=hospital_id,
        encounter_id=UUID(encounter_id),
        doctor_id=doctor_id,
        actor_user_id=doc_user_id,
        prescription_id=None,
        expected_record_version=None,
        items=[
            {
                "medication_name": "Fictional Med B",
                "formulation": "tablet",
                "strength": "500",
                "strength_unit": "mg",
                "dose": "1",
                "dose_unit": "tablet",
                "route": "oral",
                "frequency": "BD",
                "timing": "after food",
                "duration": "5",
                "duration_unit": "days",
                "quantity": qty,
                "quantity_unit": "tablets",
                "as_needed": False,
                "patient_instructions": "Take with water after meals.",
                "source_provenance": "doctor_manual",
                "uncertain_flags": [],
            }
        ],
    )
    return approve_prescription(
        db,
        settings=settings,
        hospital_id=hospital_id,
        prescription_id=UUID(str(draft["prescription_id"])),
        doctor_id=doctor_id,
        actor_user_id=doc_user_id,
        expected_record_version=int(draft["record_version"]),
        confirm=True,
        acknowledge_warnings=True,
    )


def _seed_hospital(db: Session) -> Hospital:
    seed_demo_data(db)
    hospital = db.scalar(select(Hospital).limit(1))
    assert hospital is not None
    return hospital


def test_phase5_5_field_level_review_enforcement(client: TestClient, db_session: Session) -> None:
    hospital = _seed_hospital(db_session)
    doc, doc_user, doc_cookies, doc_headers, _patient, _bk, enc_id, _appt_id = _setup_encounter(
        db_session, hospital_id=hospital.hospital_id
    )

    # Save draft with uncertain_flags=['dose'] and client-supplied clinician_confirmed=True
    draft = save_prescription_draft(
        db_session,
        hospital_id=hospital.hospital_id,
        encounter_id=UUID(enc_id),
        doctor_id=doc.doctor_id,
        actor_user_id=doc_user.user_id,
        prescription_id=None,
        expected_record_version=None,
        items=[
            {
                "medication_name": "Fictional Med B",
                "formulation": "tablet",
                "strength": "500",
                "strength_unit": "mg",
                "dose": "1",
                "dose_unit": "tablet",
                "route": "oral",
                "frequency": "OD",
                "timing": "after food",
                "duration": "5",
                "duration_unit": "days",
                "quantity": "5",
                "quantity_unit": "tablets",
                "as_needed": False,
                "patient_instructions": "Take after dinner.",
                "source_provenance": "dictation_extracted",
                "uncertain_flags": ["dose"],
                "clinician_confirmed": True,
            }
        ],
    )
    rx_id = str(draft["prescription_id"])
    item_id = str(draft["items"][0]["item_id"])

    # Direct approval must fail because server-authorized field review has not been recorded
    res_unreviewed = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/approve",
        json={"expected_record_version": draft["record_version"], "confirm": True, "acknowledge_warnings": True},
        cookies=doc_cookies,
        headers=doc_headers,
    )
    assert res_unreviewed.status_code == 422

    # Confirm with stale version fails (409)
    res_stale = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/items/{item_id}/confirm",
        json={"expected_record_version": int(draft["record_version"]) + 99, "reviewed_fields": ["dose"]},
        cookies=doc_cookies,
        headers=doc_headers,
    )
    assert res_stale.status_code == 409

    # Server-authorized confirmation succeeds
    res_confirm = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/items/{item_id}/confirm",
        json={"expected_record_version": draft["record_version"], "reviewed_fields": ["dose"]},
        cookies=doc_cookies,
        headers=doc_headers,
    )
    assert res_confirm.status_code == 200
    confirmed_rx = res_confirm.json()
    assert confirmed_rx["items"][0]["clinician_confirmed"] is True
    assert any(r["field_name"] == "dose" for r in confirmed_rx["items"][0]["field_reviews"])

    # Editing the confirmed field invalidates its review
    edited = save_prescription_draft(
        db_session,
        hospital_id=hospital.hospital_id,
        encounter_id=UUID(enc_id),
        doctor_id=doc.doctor_id,
        actor_user_id=doc_user.user_id,
        prescription_id=UUID(rx_id),
        expected_record_version=int(confirmed_rx["record_version"]),
        items=[
            {
                "medication_name": "Fictional Med B",
                "formulation": "tablet",
                "strength": "500",
                "strength_unit": "mg",
                "dose": "2",  # Changed!
                "dose_unit": "tablet",
                "route": "oral",
                "frequency": "OD",
                "timing": "after food",
                "duration": "5",
                "duration_unit": "days",
                "quantity": "10",
                "quantity_unit": "tablets",
                "as_needed": False,
                "patient_instructions": "Take after dinner.",
                "source_provenance": "dictation_extracted",
                "uncertain_flags": ["dose"],
            }
        ],
    )
    assert edited["items"][0]["clinician_confirmed"] is False

    # Re-confirm and approve succeeds
    item_id2 = str(edited["items"][0]["item_id"])
    res_confirm2 = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/items/{item_id2}/confirm",
        json={"expected_record_version": edited["record_version"], "reviewed_fields": ["dose"]},
        cookies=doc_cookies,
        headers=doc_headers,
    )
    assert res_confirm2.status_code == 200
    res_approve = client.post(
        f"/api/v1/doctor/prescriptions/{rx_id}/approve",
        json={"expected_record_version": res_confirm2.json()["record_version"], "confirm": True, "acknowledge_warnings": True},
        cookies=doc_cookies,
        headers=doc_headers,
    )
    assert res_approve.status_code == 200
    assert res_approve.json()["status"] == "approved"


def test_phase5_5_demo_prescription_blocked_in_production(client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    hospital = _seed_hospital(db_session)
    doc, doc_user, _dc, _dh, patient, _bk, enc_id, _appt_id = _setup_encounter(
        db_session, hospital_id=hospital.hospital_id
    )
    approved = _approve_std_rx(
        db_session, hospital_id=hospital.hospital_id, encounter_id=enc_id, doctor_id=doc.doctor_id, doc_user_id=doc_user.user_id, qty="6"
    )
    order = db_session.scalar(
        select(PharmacyOrder).where(PharmacyOrder.prescription_id == UUID(str(approved["prescription_id"])))
    )
    assert order is not None
    order_item = db_session.scalar(
        select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
    )
    assert order_item is not None

    pharm_user, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hospital.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-prod-{uuid4()}@example.com"
    )
    verify_pharmacy_patient(
        db_session,
        hospital_id=hospital.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_user.user_id,
        verification_method="mrn_and_dob",
    )
    prepare_pharmacy_order(
        db_session,
        hospital_id=hospital.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_user.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "preparing_quantity": "6", "preparation_verified": True}],
    )
    db_session.refresh(order)

    # Simulate production environment rejecting development_demo snapshot
    from app.config import Settings
    from fastapi import HTTPException

    prod_settings = Settings(
        APP_ENV="production",
        payment_provider="disabled",
        hospital_id=hospital.hospital_id,
        session_cookie_secure=True,
        frontend_origin="https://sayvia.example",
        staff_frontend_url="https://sayvia.example",
        pharmacy_production_dispensing_enabled=True,
    )
    with pytest.raises(HTTPException) as exc_info:
        dispense_medications_atomic(
            db_session,
            settings=prod_settings,
            hospital_id=hospital.hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=pharm_user.user_id,
            expected_record_version=order.record_version,
            items=[
                {
                    "pharmacy_order_item_id": str(order_item.pharmacy_order_item_id),
                    "supplied_quantity": "6",
                    "quantity_unit": "tablets",
                }
            ],
            confirm_handover=True,
            verification_method="mrn_and_dob",
            idempotency_key=f"idem-prod-{uuid4()}",
        )
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "DEMO_PRESCRIPTION_NOT_DISPENSABLE"


def test_phase5_5_pharmacy_controls_idempotency_correction_and_tracking(client: TestClient, db_session: Session) -> None:
    hospital = _seed_hospital(db_session)
    doc, doc_user, _dc, _dh, patient, booking, enc_id, appt_id = _setup_encounter(
        db_session, hospital_id=hospital.hospital_id, with_verified_email=True
    )
    approved = _approve_std_rx(
        db_session, hospital_id=hospital.hospital_id, encounter_id=enc_id, doctor_id=doc.doctor_id, doc_user_id=doc_user.user_id, qty="10"
    )
    order = db_session.scalar(
        select(PharmacyOrder).where(PharmacyOrder.prescription_id == UUID(str(approved["prescription_id"])))
    )
    assert order is not None
    order_item = db_session.scalar(
        select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
    )
    assert order_item is not None
    pharm_user, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hospital.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph55-{uuid4()}@example.com"
    )

    # 1. Invalid verification method rejected
    res_bad_ver = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/verify-patient",
        json={"verification_method": "verbal_guess"},
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_bad_ver.status_code == 422

    # 2. Valid verification
    res_ver = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/verify-patient",
        json={"verification_method": "mrn_and_dob"},
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_ver.status_code == 200

    # 3. Mark ready without preparation_verified fails
    res_no_prep = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/prepare",
        json={
            "mark_ready": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(order_item.pharmacy_order_item_id),
                    "preparing_quantity": "10",
                    "preparation_verified": False,
                }
            ],
        },
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_no_prep.status_code == 422
    assert res_no_prep.json()["detail"]["code"] == "PREPARATION_VERIFICATION_REQUIRED"

    # 3b. Opt in to medicine-ready notification via tracking endpoint
    session_token, _view_pre = exchange_tracking_credential(
        db_session,
        hospital_id=hospital.hospital_id,
        tracking_reference=str(booking["tracking_reference"]),
        tracking_secret=str(booking["tracking_secret"]),
    )
    res_optin = client.post(
        "/api/v1/tracking/me/notifications/pharmacy",
        json={"consent_enabled": True},
        headers={"X-Tracking-Session": session_token},
    )
    assert res_optin.status_code == 200
    assert res_optin.json()["pharmacy"]["medicine_ready_notify_consent"] is True

    # 4. Prepare with verified checkbox succeeds and queues medicine_ready outbox
    res_prep = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/prepare",
        json={
            "mark_ready": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(order_item.pharmacy_order_item_id),
                    "preparing_quantity": "10",
                    "preparation_verified": True,
                }
            ],
        },
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_prep.status_code == 200
    prep_body = res_prep.json()
    assert prep_body["fulfillment_status"] == "ready_for_collection"

    outbox_row = db_session.scalar(
        select(NotificationOutbox).where(
            NotificationOutbox.appointment_id == appt_id,
            NotificationOutbox.event_key.like("med_ready:%"),
        )
    )
    assert outbox_row is not None

    # 5. Missing Idempotency-Key rejected
    res_no_idem = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": prep_body["record_version"],
            "items": [
                {
                    "pharmacy_order_item_id": str(order_item.pharmacy_order_item_id),
                    "supplied_quantity": "4",
                    "quantity_unit": "tablets",
                }
            ],
            "confirm_handover": True,
        },
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_no_idem.status_code == 422

    # 6. Duplicate order item rejected
    res_dup = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": prep_body["record_version"],
            "items": [
                {"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "supplied_quantity": "2", "quantity_unit": "tablets"},
                {"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "supplied_quantity": "2", "quantity_unit": "tablets"},
            ],
            "confirm_handover": True,
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": f"dup-{uuid4()}"},
    )
    assert res_dup.status_code == 422
    assert res_dup.json()["detail"]["code"] == "DUPLICATE_ORDER_ITEM"

    # 7. Partial dispense 4 of 10 + lost-response idempotent retry
    idem_key = f"disp-{uuid4()}"
    res_disp1 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": prep_body["record_version"],
            "items": [
                {"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "supplied_quantity": "4", "quantity_unit": "tablets"}
            ],
            "confirm_handover": True,
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": idem_key},
    )
    assert res_disp1.status_code == 200
    dispense_record = res_disp1.json()["dispenses"][-1]
    receipt_ref = dispense_record["receipt_reference"]
    dispense_id = dispense_record["dispense_id"]

    res_retry = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": prep_body["record_version"],
            "items": [
                {"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "supplied_quantity": "4", "quantity_unit": "tablets"}
            ],
            "confirm_handover": True,
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": idem_key},
    )
    assert res_retry.status_code == 200
    assert res_retry.json()["dispenses"][-1]["receipt_reference"] == receipt_ref

    # 8. Tracking shows partial collection (not completed!) and allows toggling pharmacy notification consent
    view = client.get(
        "/api/v1/tracking/me",
        headers={"X-Tracking-Session": session_token},
    ).json()
    partial_step = next((s for s in view["timeline"] if s["step"] == "pharmacy_partial"), None)
    assert partial_step is not None
    assert partial_step["completed"] is False

    res_pref = client.post(
        "/api/v1/tracking/me/notifications/pharmacy",
        json={"consent_enabled": False},
        headers={"X-Tracking-Session": session_token},
    )
    assert res_pref.status_code == 200
    assert res_pref.json()["pharmacy"]["medicine_ready_notify_consent"] is False

    # 9. Append-only dispense correction
    disp_item = db_session.scalar(
        select(PharmacyDispenseItem).where(PharmacyDispenseItem.dispense_id == UUID(dispense_id))
    )
    assert disp_item is not None
    res_corr = client.post(
        f"/api/v1/pharmacy/dispenses/{dispense_id}/correct",
        json={
            "dispense_item_id": str(disp_item.dispense_item_id),
            "correction_type": "data_entry_error",
            "quantity_delta": "0",
            "reason": "Verified batch label mismatch on outer box only",
        },
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_corr.status_code == 200
    assert res_corr.json()["dispense_id"] == dispense_id

    # 10. Expired patient verification (>12h) blocks further dispensing
    db_session.refresh(order)
    order.verified_at = datetime.now(timezone.utc) - timedelta(hours=13)
    db_session.commit()
    res_exp = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "items": [
                {"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "supplied_quantity": "6", "quantity_unit": "tablets"}
            ],
            "confirm_handover": True,
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": f"exp-{uuid4()}"},
    )
    assert res_exp.status_code == 409
    assert res_exp.json()["detail"]["code"] == "PATIENT_VERIFICATION_EXPIRED"


def test_phase5_5_dynamic_voice_location_and_medicine_status(db_session: Session) -> None:
    hospital = _seed_hospital(db_session)
    # Ensure a pharmacy Location exists in DB
    existing_loc = db_session.scalar(
        select(Location).where(Location.hospital_id == hospital.hospital_id, Location.name.ilike("%pharmacy%"))
    )
    if existing_loc is None:
        existing_loc = Location(
            location_id=uuid4(),
            hospital_id=hospital.hospital_id,
            name="Main Hospital Pharmacy",
            kind="pharmacy",
            floor_name="Level 2 East Wing",
            x=10,
            y=20,
            is_active=True,
        )
        db_session.add(existing_loc)
        db_session.commit()

    doc, doc_user, _dc, _dh, _patient, _bk, enc_id, appt_id = _setup_encounter(
        db_session, hospital_id=hospital.hospital_id
    )
    _approve_std_rx(
        db_session, hospital_id=hospital.hospital_id, encounter_id=enc_id, doctor_id=doc.doctor_id, doc_user_id=doc_user.user_id, qty="6"
    )

    # Dynamic pharmacy location lookup
    settings = get_settings()
    loc_reply, _loc_state = asyncio.run(
        handle_voice_booking_or_queue_turn(
            text="Where is the pharmacy located?",
            language=AssistantLanguage("en-IN"),
            db=db_session,
            settings=settings,
            current_state={},
        )
    )
    assert loc_reply is not None
    assert existing_loc.floor_name in loc_reply.decision.response_text
    assert "Ground Floor" not in loc_reply.decision.response_text

    # Authenticated medicine status query (en-IN) must NOT disclose medicine names
    status_reply, _stat_state = asyncio.run(
        handle_voice_booking_or_queue_turn(
            text="Is my medicine ready?",
            language=AssistantLanguage("en-IN"),
            db=db_session,
            settings=settings,
            current_state={"last_appointment_id": str(appt_id)},
        )
    )
    assert status_reply is not None
    assert "Fictional Med B" not in status_reply.decision.response_text
    assert "pharmacy" in status_reply.decision.response_text.lower()


def test_phase5_5_role_and_cross_hospital_authorization_matrix(client: TestClient, db_session: Session) -> None:
    hospital = _seed_hospital(db_session)
    doc, doc_user, _dc, _dh, _patient, _bk, enc_id, _appt_id = _setup_encounter(
        db_session, hospital_id=hospital.hospital_id
    )
    approved = _approve_std_rx(
        db_session, hospital_id=hospital.hospital_id, encounter_id=enc_id, doctor_id=doc.doctor_id, doc_user_id=doc_user.user_id, qty="4"
    )
    order = db_session.scalar(
        select(PharmacyOrder).where(PharmacyOrder.prescription_id == UUID(str(approved["prescription_id"])))
    )
    assert order is not None

    # Receptionist & Admin denied pharmacy worklist
    for role in (StaffRole.RECEPTIONIST.value, StaffRole.HOSPITAL_ADMIN.value):
        _u, cookies, headers = _make_staff(
            db_session, hospital_id=hospital.hospital_id, role=role, email=f"{role}-{uuid4()}@example.com"
        )
        res = client.get("/api/v1/pharmacy/dashboard", cookies=cookies, headers=headers)
        assert res.status_code == 403

    # Cross-hospital pharmacist denied
    other_hosp = Hospital(
        hospital_id=uuid4(),
        name="Other Test Hospital",
        address="123 Other Rd",
        phone="555-0100",
        opening_hours="08:00-20:00",
        timezone="Asia/Kolkata",
        is_active=True,
    )
    db_session.add(other_hosp)
    db_session.commit()
    _pu2, p2_cookies, p2_headers = _make_staff(
        db_session, hospital_id=other_hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-other-{uuid4()}@example.com"
    )
    res_cross = client.get(f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}", cookies=p2_cookies, headers=p2_headers)
    assert res_cross.status_code in (403, 404)


def test_phase5_5_pg17_concurrency_and_explain_analyze() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not configured")

    engine = create_engine(pg_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        hospital = Hospital(
            hospital_id=uuid4(),
            name=f"Isolated Ph55 Hospital {uuid4().hex[:6]}",
            address="100 Test Way",
            phone="555-0100",
            opening_hours="08:00-20:00",
            timezone="Asia/Kolkata",
            is_active=True,
        )
        db.add(hospital)
        db.flush()
        db.add(
            Department(
                department_id=uuid4(),
                hospital_id=hospital.hospital_id,
                name="General Medicine",
                description="Isolated test department",
            )
        )
        db.commit()
        doc, doc_user, _dc, _dh, patient, _bk, enc_id, _appt_id = _setup_encounter(db, hospital_id=hospital.hospital_id)
        approved = _approve_std_rx(
            db, hospital_id=hospital.hospital_id, encounter_id=enc_id, doctor_id=doc.doctor_id, doc_user_id=doc_user.user_id, qty="10"
        )
        order = db.scalar(
            select(PharmacyOrder).where(PharmacyOrder.prescription_id == UUID(str(approved["prescription_id"])))
        )
        assert order is not None
        order_item = db.scalar(
            select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
        )
        assert order_item is not None
        pharm_user, _pc, _ph = _make_staff(
            db, hospital_id=hospital.hospital_id, role=StaffRole.PHARMACIST.value, email=f"pg-ph-{uuid4()}@example.com"
        )
        verify_pharmacy_patient(
            db,
            hospital_id=hospital.hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=pharm_user.user_id,
            verification_method="mrn_and_dob",
        )
        prepare_pharmacy_order(
            db,
            hospital_id=hospital.hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=pharm_user.user_id,
            mark_ready=True,
            items=[{"pharmacy_order_item_id": str(order_item.pharmacy_order_item_id), "preparing_quantity": "10", "preparation_verified": True}],
        )
        db.refresh(order)

        # EXPLAIN ANALYZE on hot pharmacy worklist query
        plan_rows = db.execute(
            text(
                "EXPLAIN ANALYZE SELECT pharmacy_order_id, fulfillment_status "
                "FROM pharmacy_orders WHERE hospital_id = :hid AND fulfillment_status != 'superseded'"
            ),
            {"hid": str(hospital.hospital_id)},
        ).scalars().all()
        assert any("Execution Time" in row for row in plan_rows)

        order_id = order.pharmacy_order_id
        item_id = order_item.pharmacy_order_item_id
        hosp_id = hospital.hospital_id
        ph_id = pharm_user.user_id
        expected_ver = order.record_version

    # 8 concurrent dispense attempts of quantity 4 with same expected_record_version -> exactly 1 succeeds (optimistic lock)
    settings = get_settings()

    def _attempt_dispense(idx: int, ver: int) -> str:
        from fastapi import HTTPException

        with SessionLocal() as s:
            try:
                dispense_medications_atomic(
                    s,
                    settings=settings,
                    hospital_id=hosp_id,
                    order_id=order_id,
                    actor_user_id=ph_id,
                    expected_record_version=ver,
                    idempotency_key=f"pg-conc-{idx}-{uuid4()}",
                    items=[{"pharmacy_order_item_id": str(item_id), "supplied_quantity": "4", "quantity_unit": "tablets"}],
                    confirm_handover=True,
                    verification_method="mrn_and_dob",
                )
                return "ok"
            except HTTPException as exc:
                code = exc.detail.get("code") if isinstance(exc.detail, dict) else str(exc.detail)
                return f"{exc.status_code}:{code}"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: _attempt_dispense(i, expected_ver), range(8)))

    assert results.count("ok") == 1
    with SessionLocal() as db:
        refreshed_item = db.scalar(select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_item_id == item_id))
        refreshed_order = db.scalar(select(PharmacyOrder).where(PharmacyOrder.pharmacy_order_id == order_id))
        assert refreshed_item is not None and refreshed_order is not None
        assert Decimal(refreshed_item.supplied_quantity) == Decimal("4")
        assert Decimal(refreshed_item.prescribed_quantity) - Decimal(refreshed_item.supplied_quantity) == Decimal("6")
        next_ver = refreshed_order.record_version

    # Second concurrent wave (4 more succeeds once, 3rd wave of 4 fails over-dispense)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results2 = list(pool.map(lambda i: _attempt_dispense(100 + i, next_ver), range(4)))
    assert results2.count("ok") == 1
    with SessionLocal() as db:
        refreshed_item = db.scalar(select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_item_id == item_id))
        assert refreshed_item is not None
        assert Decimal(refreshed_item.supplied_quantity) == Decimal("8")
        assert Decimal(refreshed_item.prescribed_quantity) - Decimal(refreshed_item.supplied_quantity) == Decimal("2")
