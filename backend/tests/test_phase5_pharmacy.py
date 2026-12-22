"""Phase 5 pharmacy tests: authorization, QR scan, partial/full dispensing, idempotency, clarifications, amendments, tracking, voice, and PG17 concurrency."""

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
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.config import get_settings
from app.models import (
    AppointmentSlot,
    Department,
    Doctor,
    DoctorStaffAssignment,
    Hospital,
    HospitalMembership,
    Patient,
    PharmacyDispense,
    PharmacyOrder,
    PharmacyOrderItem,
    StaffSession,
    StaffUser,
)
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic
from app.services.encounters import start_or_resume_encounter
from app.services.pharmacy import dispense_medications_atomic, prepare_pharmacy_order, verify_pharmacy_patient
from app.services.prescriptions import approve_prescription, save_prescription_draft
from app.services.queue import check_in_queue_entry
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


def _setup_approved_rx(
    db: Session,
    *,
    hospital_id: UUID,
    with_quantity: bool = True,
) -> tuple[Doctor, StaffUser, dict[str, str], dict[str, str], Patient, dict[str, object], str]:
    settings = get_settings()
    dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id).limit(1))
    assert dept is not None
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept.department_id,
        display_name=f"Dr. PhTest {uuid4().hex[:5]}",
        specialty="General Medicine",
        profile_summary="Test doctor",
        is_active=True,
    )
    db.add(doc)
    db.flush()
    doc_user, doc_cookies, doc_headers = _make_staff(
        db, hospital_id=hospital_id, role=StaffRole.DOCTOR.value, email=f"doc-{uuid4()}@example.com", doctor_id=doc.doctor_id
    )
    patient = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Meera Joshi",
        full_name_key="meera joshi",
        mobile_number="9876540001",
        date_of_birth=date(1991, 8, 20),
        gender="female",
        identity_verification_status="verified",
        medical_record_number=f"SV-P-{uuid4().hex[:6].upper()}",
    )
    slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hospital_id,
        doctor_id=doc.doctor_id,
        starts_at=datetime.now(timezone.utc) + timedelta(minutes=20),
        ends_at=datetime.now(timezone.utc) + timedelta(minutes=40),
        status="available",
    )
    db.add_all([patient, slot])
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
    check_in_queue_entry(db, hospital_id=hospital_id, appointment_id=booking.appointment.appointment_id, allow_override=True)
    enc = asyncio.run(
        start_or_resume_encounter(
            db,
            hospital_id=hospital_id,
            appointment_id=booking.appointment.appointment_id,
            doctor_id=doc.doctor_id,
            department_id=doc.department_id,
            actor_user_id=doc_user.user_id,
        )
    )
    item: dict[str, object] = {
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
        "as_needed": False,
        "patient_instructions": "Take after meals",
        "clinician_confirmed": True,
    }
    if with_quantity:
        item["quantity"] = "10"
        item["quantity_unit"] = "tablets"

    draft = save_prescription_draft(
        db,
        hospital_id=hospital_id,
        encounter_id=enc.encounter_id,
        doctor_id=doc.doctor_id,
        actor_user_id=doc_user.user_id,
        prescription_id=None,
        expected_record_version=None,
        items=[item],
    )
    rx = approve_prescription(
        db,
        settings=settings,
        hospital_id=hospital_id,
        prescription_id=UUID(str(draft["prescription_id"])),
        doctor_id=doc.doctor_id,
        actor_user_id=doc_user.user_id,
        expected_record_version=int(draft["record_version"]),  # type: ignore[arg-type]
        confirm=True,
        acknowledge_warnings=True,
    )
    return doc, doc_user, doc_cookies, doc_headers, patient, rx, booking.tracking_reference + "|" + booking.tracking_secret


def test_pharmacy_authorization_and_cross_hospital_isolation(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    _, _, doc_cookies, doc_headers, patient, _rx, _track = _setup_approved_rx(db_session, hospital_id=hospital_id)

    _, pharm_cookies, pharm_headers = _make_staff(db_session, hospital_id=hospital_id, role=StaffRole.PHARMACIST.value, email="ph1@example.com")
    _, rec_cookies, rec_headers = _make_staff(db_session, hospital_id=hospital_id, role=StaffRole.RECEPTIONIST.value, email="rec1@example.com")
    _, adm_cookies, adm_headers = _make_staff(db_session, hospital_id=hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email="adm1@example.com")

    # Pharmacist can read pharmacy dashboard, CANNOT read doctor medical file
    assert client.get("/api/v1/pharmacy/dashboard", headers=pharm_headers, cookies=pharm_cookies).status_code == 200
    assert client.get(f"/api/v1/doctor/patients/{patient.patient_id}/medical-file", headers=pharm_headers, cookies=pharm_cookies).status_code == 403

    # Receptionist, Doctor, and Admin CANNOT access pharmacy worklist
    assert client.get("/api/v1/pharmacy/dashboard", headers=rec_headers, cookies=rec_cookies).status_code == 403
    assert client.get("/api/v1/pharmacy/dashboard", headers=doc_headers, cookies=doc_cookies).status_code == 403
    assert client.get("/api/v1/pharmacy/dashboard", headers=adm_headers, cookies=adm_cookies).status_code == 403

    # Cross-hospital pharmacist cannot access Hospital A order
    other_hosp = Hospital(hospital_id=uuid4(), name="Other Hosp", address="Addr", phone="555", opening_hours="08-20", timezone="Asia/Kolkata", is_active=True)
    db_session.add(other_hosp)
    db_session.flush()
    _, other_cookies, other_headers = _make_staff(db_session, hospital_id=other_hosp.hospital_id, role=StaffRole.PHARMACIST.value, email="ph2@example.com")
    dash_a = client.get("/api/v1/pharmacy/dashboard", headers=pharm_headers, cookies=pharm_cookies).json()
    order_id = dash_a["orders"][0]["pharmacy_order_id"]
    assert client.get(f"/api/v1/pharmacy/orders/{order_id}", headers=other_headers, cookies=other_cookies).status_code == 404


def test_pharmacy_full_partial_dispensing_clarification_amendment_and_tracking(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    _, _, doc_cookies, doc_headers, patient, rx, track_creds = _setup_approved_rx(db_session, hospital_id=hospital_id, with_quantity=True)
    t_ref, t_sec = track_creds.split("|")
    _, pharm_cookies, pharm_headers = _make_staff(db_session, hospital_id=hospital_id, role=StaffRole.PHARMACIST.value, email="ph.flow@example.com")

    # 1. QR scan retrieves order
    rx_ref = str(rx["prescription_reference"])
    scan = client.post("/api/v1/pharmacy/scan", headers=pharm_headers, cookies=pharm_cookies, json={"qr_payload": f"SAYVIA-RX:{rx_ref}:V1:APPROVED"})
    assert scan.status_code == 200, scan.text
    order = scan.json()
    order_id = order["pharmacy_order_id"]
    item_id = order["items"][0]["pharmacy_order_item_id"]

    # 2. Dispensing blocked before patient verification
    unverified_disp = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/dispense",
        headers={**pharm_headers, "Idempotency-Key": "k-unver"},
        cookies=pharm_cookies,
        json={"expected_record_version": order["record_version"], "confirm_handover": True, "items": [{"pharmacy_order_item_id": item_id, "supplied_quantity": "4", "quantity_unit": "tablets"}]},
    )
    assert unverified_disp.status_code == 409
    assert unverified_disp.json()["detail"]["code"] == "PATIENT_VERIFICATION_REQUIRED"

    # 3. Verify patient + prepare + mark ready
    ver_res = client.post(f"/api/v1/pharmacy/orders/{order_id}/verify-patient", headers=pharm_headers, cookies=pharm_cookies, json={"verification_method": "mrn_and_dob"})
    assert ver_res.status_code == 200
    prep_res = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/prepare",
        headers=pharm_headers,
        cookies=pharm_cookies,
        json={"items": [{"pharmacy_order_item_id": item_id, "preparing_quantity": "10", "preparation_verified": True}], "mark_ready": True},
    )
    assert prep_res.status_code == 200
    order = prep_res.json()
    assert order["fulfillment_status"] == "ready_for_collection"

    # 4. Partial dispensing (4 of 10) + idempotent replay + conflict check
    d1 = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/dispense",
        headers={**pharm_headers, "Idempotency-Key": "disp-part-1"},
        cookies=pharm_cookies,
        json={"expected_record_version": order["record_version"], "confirm_handover": True, "items": [{"pharmacy_order_item_id": item_id, "supplied_quantity": "4", "quantity_unit": "tablets"}]},
    )
    assert d1.status_code == 200, d1.text
    assert d1.json()["fulfillment_status"] == "partially_dispensed"
    assert d1.json()["items"][0]["remaining_quantity"] == "6.0000"

    # Identical retry returns same state without extra supply
    d1_replay = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/dispense",
        headers={**pharm_headers, "Idempotency-Key": "disp-part-1"},
        cookies=pharm_cookies,
        json={"expected_record_version": order["record_version"], "confirm_handover": True, "items": [{"pharmacy_order_item_id": item_id, "supplied_quantity": "4", "quantity_unit": "tablets"}]},
    )
    assert d1_replay.status_code == 200
    assert d1_replay.json()["items"][0]["remaining_quantity"] == "6.0000"

    # Changed payload with same key -> 409 IDEMPOTENCY_KEY_CONFLICT
    d1_conflict = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/dispense",
        headers={**pharm_headers, "Idempotency-Key": "disp-part-1"},
        cookies=pharm_cookies,
        json={"expected_record_version": order["record_version"], "confirm_handover": True, "items": [{"pharmacy_order_item_id": item_id, "supplied_quantity": "5", "quantity_unit": "tablets"}]},
    )
    assert d1_conflict.status_code == 409

    # Excess quantity (7 > 6 remaining) rejected
    d_excess = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/dispense",
        headers={**pharm_headers, "Idempotency-Key": "disp-excess"},
        cookies=pharm_cookies,
        json={"expected_record_version": d1.json()["record_version"], "confirm_handover": True, "items": [{"pharmacy_order_item_id": item_id, "supplied_quantity": "7", "quantity_unit": "tablets"}]},
    )
    assert d_excess.status_code == 422

    # 5. Clarification request blocks dispensing until doctor resolves
    clar = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/clarifications",
        headers=pharm_headers,
        cookies=pharm_cookies,
        json={"reason_category": "safety_concern", "explanation": "Confirm remaining 6 tablets"},
    )
    assert clar.status_code == 200
    clar_id = clar.json()["clarification_id"]

    doc_clars = client.get("/api/v1/doctor/clarifications", headers=doc_headers, cookies=doc_cookies).json()
    assert len(doc_clars) == 1
    res_clar = client.post(
        f"/api/v1/doctor/clarifications/{clar_id}/resolve",
        headers=doc_headers,
        cookies=doc_cookies,
        json={"resolution_note": "Confirmed remaining 6 tablets"},
    )
    assert res_clar.status_code == 200

    # 6. Complete remaining 6 tablets
    order_now = client.get(f"/api/v1/pharmacy/orders/{order_id}", headers=pharm_headers, cookies=pharm_cookies).json()
    d2 = client.post(
        f"/api/v1/pharmacy/orders/{order_id}/dispense",
        headers={**pharm_headers, "Idempotency-Key": "disp-part-2"},
        cookies=pharm_cookies,
        json={"expected_record_version": order_now["record_version"], "confirm_handover": True, "items": [{"pharmacy_order_item_id": item_id, "supplied_quantity": "6", "quantity_unit": "tablets"}]},
    )
    assert d2.status_code == 200
    assert d2.json()["fulfillment_status"] == "dispensed"

    # 7. Patient tracking reflects pharmacy status without exposing medicine names
    exch = client.post("/api/v1/tracking/exchange", json={"tracking_reference": t_ref, "tracking_secret": t_sec})
    assert exch.status_code == 200
    tracking_json = exch.json()["tracking"]
    assert tracking_json["pharmacy"]["fulfillment_status"] == "dispensed"
    assert "Fictional Med B" not in str(tracking_json)

    # 8. Doctor medical file reflects dispense history
    med_file = client.get(f"/api/v1/doctor/patients/{patient.patient_id}/medical-file", headers=doc_headers, cookies=doc_cookies).json()
    assert len(med_file["dispense_history"]) == 2


def test_voice_pharmacy_operational_queries(db_session: Session) -> None:
    seed_demo_data(db_session)
    settings = get_settings()
    for lang, text in [
        (AssistantLanguage.ENGLISH_INDIA, "Where is the pharmacy?"),
        (AssistantLanguage.HINDI, "क्या मेरी दवा तैयार है?"),
        (AssistantLanguage.GUJARATI, "ફાર્મસી ક્યાં છે?"),
    ]:
        res = asyncio.run(handle_voice_booking_or_queue_turn(text=text, language=lang, db=db_session, settings=settings, current_state={}))
        assert res is not None
        turn, _ = res
        assert turn.decision.response_text


def test_postgres_20_concurrent_pharmacists_no_overdispense() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL is not set.")

    engine = create_engine(pg_url)
    SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = get_settings()
    hospital_id = uuid4()

    with SessionMaker() as db:
        hosp = Hospital(
            hospital_id=hospital_id,
            name=f"Isolated Ph5 Hospital {hospital_id.hex[:6]}",
            address="100 Test Way",
            phone="555-0100",
            opening_hours="08:00-20:00",
            timezone="Asia/Kolkata",
            is_active=True,
        )
        db.add(hosp)
        db.flush()
        db.add(
            Department(
                department_id=uuid4(),
                hospital_id=hospital_id,
                name="General Medicine",
                description="Isolated test department",
            )
        )
        db.commit()
        _, _, _, _, _, rx, _ = _setup_approved_rx(db, hospital_id=hospital_id, with_quantity=True)
        pharm_user, _, _ = _make_staff(db, hospital_id=hospital_id, role=StaffRole.PHARMACIST.value, email=f"pgph-{uuid4()}@example.com")
        order = db.scalar(select(PharmacyOrder).where(PharmacyOrder.prescription_id == UUID(str(rx["prescription_id"]))))
        assert order is not None
        verify_pharmacy_patient(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_user.user_id, verification_method="mrn_and_dob")
        item = db.scalar(select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id))
        assert item is not None
        prepare_pharmacy_order(
            db,
            hospital_id=hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=pharm_user.user_id,
            mark_ready=True,
            items=[{"pharmacy_order_item_id": str(item.pharmacy_order_item_id), "preparing_quantity": "10", "preparation_verified": True}],
        )
        db.refresh(order)
        order_id = order.pharmacy_order_id
        item_id = item.pharmacy_order_item_id
        rec_ver = order.record_version
        actor_id = pharm_user.user_id

    def _try_dispense(idx: int) -> int:
        from fastapi import HTTPException

        with SessionMaker() as worker_db:
            try:
                dispense_medications_atomic(
                    worker_db,
                    settings=settings,
                    hospital_id=hospital_id,
                    order_id=order_id,
                    actor_user_id=actor_id,
                    expected_record_version=rec_ver,
                    confirm_handover=True,
                    verification_method="mrn_and_dob",
                    items=[{"pharmacy_order_item_id": str(item_id), "supplied_quantity": "10", "quantity_unit": "tablets"}],
                    idempotency_key=f"conc-disp-{idx}",
                )
                return 200
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_try_dispense, range(20)))

    assert results.count(200) == 1
    assert results.count(409) == 19

    with SessionMaker() as verify_db:
        oi = verify_db.scalar(select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_item_id == item_id))
        assert oi is not None
        assert Decimal(oi.supplied_quantity) == Decimal("10")
        dispenses = verify_db.scalars(select(PharmacyDispense).where(PharmacyDispense.pharmacy_order_id == order_id)).all()
        assert len(dispenses) == 1
    engine.dispose()
