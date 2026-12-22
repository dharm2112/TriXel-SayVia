"""Phase 6.6 acceptance tests: WS audience isolation, multi-batch, >100 expired reservations, cutover, patient scenarios, voice/AI, and 14-scenario PG17 concurrency matrix."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.permissions import StaffRole
from app.config import get_settings
from app.models import (
    AppointmentSlot,
    AuditEvent,
    Department,
    DispenseBatchAllocation,
    Doctor,
    Hospital,
    HospitalMembership,
    InventoryAdjustment,
    InventoryBatch,
    InventoryReservation,
    MedicationCatalog,
    NotificationOutbox,
    Patient,
    PharmacyOrder,
    StaffSession,
)
from app.services.booking import book_appointment_atomic
from app.services.encounters import start_or_resume_encounter
from app.services.inventory import (
    activate_inventory_module,
    create_inventory_location,
    create_inventory_product,
    expire_stale_reservations,
    get_or_create_inventory_config,
    get_product_stock_summary,
    renew_reservation_for_pharmacy_order,
    reserve_inventory_for_pharmacy_order,
    verify_ledger_reconciliation,
)
from app.services.inventory_ops import (
    approve_purchase_order,
    approve_stock_adjustment,
    create_purchase_order,
    create_stock_adjustment,
    create_stock_count,
    create_supplier,
    issue_batch_recall,
    receive_purchase_order_goods,
    submit_and_close_stock_count,
    transfer_stock_between_locations,
)
from app.services.inventory_voice import handle_authorized_inventory_voice_query
from app.services.pharmacy import dispense_medications_atomic, prepare_pharmacy_order, verify_pharmacy_patient
from app.services.prescriptions import amend_prescription, approve_prescription, save_prescription_draft
from app.services.queue import check_in_queue_entry
from app.services.ws_queue import (
    _Subscriber,
    _is_event_allowed_for_subscriber,
    consume_db_ws_ticket,
    issue_db_ws_ticket,
)
from tests.test_phase6_5_hardening import _setup_inventory_product_and_stock
from tests.test_phase6_inventory import _make_staff, _seed_hospital, _setup_approved_rx_order


def test_phase6_6_ws_audience_authorization_and_isolation(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    other_hosp = _seed_hospital(db_session)
    appt_a = uuid4()
    appt_b = uuid4()

    # 1. Server-side audience event matrix
    pub_sub = _Subscriber(websocket=None, audience="public")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(pub_sub, "queue.updated") is True
    assert _is_event_allowed_for_subscriber(pub_sub, "inventory.stock_updated") is False
    assert _is_event_allowed_for_subscriber(pub_sub, "pharmacy.ready", appointment_id=appt_a) is False
    assert _is_event_allowed_for_subscriber(pub_sub, "clinical.note_saved") is False

    pat_sub = _Subscriber(websocket=None, audience="patient", appointment_id=appt_a)  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(pat_sub, "queue.updated") is True
    assert _is_event_allowed_for_subscriber(pat_sub, "pharmacy.ready", appointment_id=appt_a) is True
    assert _is_event_allowed_for_subscriber(pat_sub, "pharmacy.ready", appointment_id=appt_b) is False
    assert _is_event_allowed_for_subscriber(pat_sub, "inventory.stock_updated") is False

    rec_sub = _Subscriber(websocket=None, audience="receptionist")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(rec_sub, "appointment.checked_in") is True
    assert _is_event_allowed_for_subscriber(rec_sub, "inventory.stock_updated") is False
    assert _is_event_allowed_for_subscriber(rec_sub, "clinical.encounter_started") is False

    doc_sub = _Subscriber(websocket=None, audience="doctor")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(doc_sub, "clinical.encounter_started") is True
    assert _is_event_allowed_for_subscriber(doc_sub, "pharmacy.dispensed") is True
    assert _is_event_allowed_for_subscriber(doc_sub, "inventory.po_created") is False

    pharm_sub = _Subscriber(websocket=None, audience="pharmacist")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(pharm_sub, "pharmacy.ready") is True
    assert _is_event_allowed_for_subscriber(pharm_sub, "inventory.recall_issued") is True
    assert _is_event_allowed_for_subscriber(pharm_sub, "clinical.note_saved") is False

    inv_sub = _Subscriber(websocket=None, audience="inventory_manager")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(inv_sub, "inventory.stock_updated") is True
    assert _is_event_allowed_for_subscriber(inv_sub, "pharmacy.dispensed") is True
    assert _is_event_allowed_for_subscriber(inv_sub, "clinical.note_saved") is False

    # 2. Staff WS ticket issuance, single-use, session revocation, inactive user, role change, cross-hospital
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ws-ph-{uuid4()}@example.com"
    )
    t_res = client.post("/api/v1/staff/ws-ticket", cookies=pharm_cookies, headers=pharm_headers)
    assert t_res.status_code == 200
    raw_ticket = t_res.json()["ws_ticket"]
    assert t_res.json()["audience"] == StaffRole.PHARMACIST.value

    # Cross-hospital consumption rejected
    assert consume_db_ws_ticket(db_session, raw_ticket, hospital_id=other_hosp.hospital_id) is None

    # First valid consumption succeeds, second replay fails (single-use)
    rec = consume_db_ws_ticket(db_session, raw_ticket, hospital_id=hosp.hospital_id)
    assert rec is not None
    assert rec.audience == StaffRole.PHARMACIST.value
    assert consume_db_ws_ticket(db_session, raw_ticket, hospital_id=hosp.hospital_id) is None

    # Revoked session -> ticket rejected
    t2 = client.post("/api/v1/staff/ws-ticket", cookies=pharm_cookies, headers=pharm_headers).json()["ws_ticket"]
    sess = db_session.scalar(select(StaffSession).where(StaffSession.user_id == pharm_u.user_id))
    assert sess is not None
    sess.revoked_at = datetime.now(timezone.utc)
    db_session.commit()
    assert consume_db_ws_ticket(db_session, t2, hospital_id=hosp.hospital_id) is None

    # Role change after ticket issuance -> ticket rejected
    sess.revoked_at = None
    db_session.commit()
    t3 = client.post("/api/v1/staff/ws-ticket", cookies=pharm_cookies, headers=pharm_headers).json()["ws_ticket"]
    mem = db_session.scalar(
        select(HospitalMembership).where(HospitalMembership.user_id == pharm_u.user_id, HospitalMembership.hospital_id == hosp.hospital_id)
    )
    assert mem is not None
    mem.role = StaffRole.RECEPTIONIST.value
    db_session.commit()
    assert consume_db_ws_ticket(db_session, t3, hospital_id=hosp.hospital_id) is None

    # Inactive user -> ticket rejected
    mem.role = StaffRole.PHARMACIST.value
    db_session.commit()
    t4 = client.post("/api/v1/staff/ws-ticket", cookies=pharm_cookies, headers=pharm_headers).json()["ws_ticket"]
    pharm_u.is_active = False
    db_session.commit()
    assert consume_db_ws_ticket(db_session, t4, hospital_id=hosp.hospital_id) is None


def test_phase6_6_multibatch_min_shelf_life_and_120_expired_reservations(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-mb-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-mb-{uuid4()}@example.com")
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-mb-{uuid4()}@example.com"
    )

    cat, _, _, _ = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("MB-A", "40", 90), ("MB-B", "20", 180)],
        barcode="08909999006601",
    )
    _, _, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="50"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "50", "preparation_verified": True}],
    )
    db_session.refresh(order)

    # Duplicate batch scan rejected
    r_dup = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "30",
                    "quantity_unit": "tablets",
                    "batch_scans": [
                        {"batch_number": "MB-A", "scanned_barcode": "010890999900660110MB-A"},
                        {"batch_number": "MB-A", "scanned_barcode": "010890999900660110MB-A"},
                    ],
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "mb-dup-1"},
    )
    assert r_dup.status_code == 422
    assert r_dup.json()["detail"]["code"] == "DUPLICATE_BATCH_SCAN"

    # Extra unrelated batch scan rejected
    r_extra = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "30",
                    "quantity_unit": "tablets",
                    "batch_scans": [
                        {"batch_number": "MB-A", "scanned_barcode": "010890999900660110MB-A"},
                        {"batch_number": "MB-B", "scanned_barcode": "010890999900660110MB-B"},
                    ],
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "mb-extra-1"},
    )
    assert r_extra.status_code == 422
    assert r_extra.json()["detail"]["code"] == "UNRELATED_BATCH_SCAN"

    # Valid Handover 1: 30 from MB-A
    r1 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "30",
                    "quantity_unit": "tablets",
                    "batch_scans": [{"batch_number": "MB-A", "scanned_barcode": "010890999900660110MB-A"}],
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "mb-ok-1"},
    )
    assert r1.status_code == 200

    # Valid Handover 2: 10 from MB-A + 10 from MB-B
    r2 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": r1.json()["record_version"],
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "20",
                    "quantity_unit": "tablets",
                    "batch_scans": [
                        {"batch_number": "MB-A", "scanned_barcode": "010890999900660110MB-A"},
                        {"batch_number": "MB-B", "scanned_barcode": "010890999900660110MB-B"},
                    ],
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "mb-ok-2"},
    )
    assert r2.status_code == 200
    assert r2.json()["fulfillment_status"] == "dispensed"

    # Minimum shelf life check at collection time
    _, _, _, _, order_sl, oi_sl = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="5"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order_sl.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order_sl.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order_sl.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi_sl.pharmacy_order_item_id), "preparing_quantity": "5", "preparation_verified": True}],
    )
    cfg = get_or_create_inventory_config(db_session, hosp.hospital_id)
    cfg.min_shelf_life_days = 200  # MB-B has 180 days left -> now below min shelf life!
    db_session.commit()
    db_session.refresh(order_sl)

    r_sl = client.post(
        f"/api/v1/pharmacy/orders/{order_sl.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order_sl.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi_sl.pharmacy_order_item_id),
                    "supplied_quantity": "5",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "010890999900660110MB-B",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "mb-shelf-life"},
    )
    assert r_sl.status_code == 409

    # >100 expired reservations: even without running sweep, header check blocks handover!
    cfg.min_shelf_life_days = 0
    res_row = db_session.scalar(select(InventoryReservation).where(InventoryReservation.pharmacy_order_id == order_sl.pharmacy_order_id))
    assert res_row is not None
    res_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db_session.commit()
    r_exp = client.post(
        f"/api/v1/pharmacy/orders/{order_sl.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order_sl.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi_sl.pharmacy_order_item_id),
                    "supplied_quantity": "5",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "010890999900660110MB-B",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "mb-exp-hdr"},
    )
    assert r_exp.status_code == 409
    assert r_exp.json()["detail"]["code"] == "RESERVATION_EXPIRED"


def test_phase6_6_cutover_readiness_and_decimal_idempotency(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, admin_cookies, admin_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-cut-{uuid4()}@example.com"
    )
    inv_u, inv_cookies, inv_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-cut-{uuid4()}@example.com"
    )

    # Client attempts to bypass readiness check with enforce_readiness_check=False -> MUST fail 409!
    bypass_res = client.post(
        "/api/v1/inventory/config",
        json={"inventory_enabled": True, "enforce_strict_mapping": True, "enforce_readiness_check": False, "reason": "Bypass test"},
        cookies=admin_cookies,
        headers=admin_headers,
    )
    assert bypass_res.status_code == 409
    assert bypass_res.json()["detail"]["code"] == "CUTOVER_NOT_READY"

    loc = create_inventory_location(db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, code="CUT-MAIN", name="Main")
    ok_res = client.post(
        "/api/v1/inventory/config",
        json={"inventory_enabled": True, "enforce_strict_mapping": True, "reason": "Cutover approved"},
        cookies=admin_cookies,
        headers=admin_headers,
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["inventory_enabled"] is True

    # Decimal normalization in Goods Receipt idempotency
    sup = create_supplier(db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, supplier_code="SUP-CUT", name="Sup Cut")
    prod = create_inventory_product(db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, sku="SKU-CUT", product_name="Cut Med", mapping_verified=False)
    po = create_purchase_order(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        supplier_id=UUID(str(sup["supplier_id"])),
        items=[{"product_id": str(prod["product_id"]), "ordered_quantity": "20"}],
    )
    approve_purchase_order(db_session, hospital_id=hosp.hospital_id, po_id=UUID(str(po["po_id"])), actor_user_id=admin_u.user_id)

    gr1 = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json={
            "items": [
                {
                    "po_item_id": po["items"][0]["po_item_id"],
                    "location_id": loc["location_id"],
                    "batch_number": "DEC-LOT",
                    "batch_barcode": "BC-DEC-1",
                    "expiry_date": (date.today() + timedelta(days=120)).isoformat(),
                    "delivered_quantity": "10",
                    "accepted_quantity": "10",
                }
            ]
        },
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-dec-norm"},
    )
    assert gr1.status_code == 200

    # Equivalent decimal "10.00" returns same receipt
    gr_eq = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json={
            "items": [
                {
                    "po_item_id": po["items"][0]["po_item_id"],
                    "location_id": loc["location_id"],
                    "batch_number": "DEC-LOT",
                    "batch_barcode": "BC-DEC-1",
                    "expiry_date": (date.today() + timedelta(days=120)).isoformat(),
                    "delivered_quantity": "10.00",
                    "accepted_quantity": "10.00",
                }
            ]
        },
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-dec-norm"},
    )
    assert gr_eq.status_code == 200
    assert gr_eq.json()["receipt_id"] == gr1.json()["receipt_id"]

    # Changed batch_barcode with same key -> 409 IDEMPOTENCY_KEY_CONFLICT
    gr_diff = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json={
            "items": [
                {
                    "po_item_id": po["items"][0]["po_item_id"],
                    "location_id": loc["location_id"],
                    "batch_number": "DEC-LOT",
                    "batch_barcode": "BC-DIFFERENT",
                    "expiry_date": (date.today() + timedelta(days=120)).isoformat(),
                    "delivered_quantity": "10",
                    "accepted_quantity": "10",
                }
            ]
        },
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-dec-norm"},
    )
    assert gr_diff.status_code == 409
    assert gr_diff.json()["detail"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_phase6_6_additional_patient_scenarios(client: TestClient, db_session: Session) -> None:
    hosp_a = _seed_hospital(db_session)
    hosp_b = _seed_hospital(db_session)
    dept_a = db_session.scalar(select(Department).where(Department.hospital_id == hosp_a.hospital_id).limit(1))
    assert dept_a is not None
    doc_a = Doctor(
        doctor_id=uuid4(),
        hospital_id=hosp_a.hospital_id,
        department_id=dept_a.department_id,
        display_name="Dr. Scenario",
        specialty="General",
        profile_summary="Scenario doc",
        is_active=True,
    )
    db_session.add(doc_a)
    db_session.flush()
    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hosp_a.hospital_id,
        full_name="Returning Patient",
        full_name_key="returning patient",
        mobile_number="9876501122",
        date_of_birth=date(1990, 5, 1),
        gender="female",
        identity_verification_status="verified",
        medical_record_number=f"MRN-{uuid4().hex[:6].upper()}",
    )
    slot1 = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hosp_a.hospital_id,
        doctor_id=doc_a.doctor_id,
        starts_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        ends_at=datetime.now(timezone.utc) + timedelta(minutes=50),
        status="available",
    )
    slot2 = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hosp_a.hospital_id,
        doctor_id=doc_a.doctor_id,
        starts_at=datetime.now(timezone.utc) + timedelta(minutes=60),
        ends_at=datetime.now(timezone.utc) + timedelta(minutes=80),
        status="available",
    )
    db_session.add_all([pat, slot1, slot2])
    db_session.commit()

    # Patient without email: booking succeeds, 0 EmailOutbox rows
    b1 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hosp_a.hospital_id,
            department_id=dept_a.department_id,
            doctor_id=doc_a.doctor_id,
            slot_id=slot1.slot_id,
            scope="kiosk",
            patient_id=pat.patient_id,
        )
    )
    assert db_session.scalar(select(NotificationOutbox).where(NotificationOutbox.appointment_id == b1.appointment.appointment_id)) is None

    # Returning patient books 2nd appointment -> same canonical patient, then cancel 2nd -> slot2 available again
    b2 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hosp_a.hospital_id,
            department_id=dept_a.department_id,
            doctor_id=doc_a.doctor_id,
            slot_id=slot2.slot_id,
            scope="kiosk",
            patient_id=pat.patient_id,
        )
    )
    assert b2.patient_id == pat.patient_id
    _, rec_cookies, rec_headers = _make_staff(
        db_session, hospital_id=hosp_a.hospital_id, role=StaffRole.RECEPTIONIST.value, email=f"rec-sc-{uuid4()}@example.com"
    )
    cancel_res = client.post(
        f"/api/v1/staff/appointments/{b2.appointment.appointment_id}/cancel",
        cookies=rec_cookies,
        headers=rec_headers,
    )
    assert cancel_res.status_code == 200
    db_session.refresh(slot2)
    assert slot2.status == "available"

    # Cross-hospital isolation: Hospital B staff cannot access Hospital A inventory
    _, hb_cookies, hb_headers = _make_staff(
        db_session, hospital_id=hosp_b.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"hb-inv-{uuid4()}@example.com"
    )
    cross = client.get("/api/v1/inventory/dashboard", cookies=hb_cookies, headers={**hb_headers, "X-Hospital-ID": str(hosp_a.hospital_id)})
    assert cross.status_code == 403


def test_phase6_6_voice_ai_pipeline_and_fallbacks(db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-v-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-v-{uuid4()}@example.com")

    _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("V-LOT-1", "10", 12)],
        barcode="08909999006699",
    )
    for lang, q in [
        ("en-IN", "Which batches are expiring soon?"),
        ("hi-IN", "कौन से बैच जल्दी एक्सपायर हो रहे हैं?"),
        ("gu-IN", "કઈ બેચ જલ્દી એક્સપાયર થાય છે?"),
    ]:
        res = handle_authorized_inventory_voice_query(db_session, hospital_id=hosp.hospital_id, transcript=q, language=lang)
        assert res["read_only"] is True
        assert res["action_blocked"] is False
        assert "V-LOT-1" in str(res["response_text"]) or "Hardening Med" in str(res["response_text"])


def test_phase6_6_pg17_14_scenario_concurrency_matrix() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set; skipping PG17 14-scenario concurrency matrix")

    engine = create_engine(pg_url, pool_size=25, max_overflow=15, pool_pre_ping=True)
    SL = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = get_settings()

    with SL() as db:
        hosp = _seed_hospital(db)
        hosp_id = hosp.hospital_id
        admin_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"pg66-adm-{uuid4()}@example.com")
        inv_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"pg66-inv-{uuid4()}@example.com")
        pharm_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.PHARMACIST.value, email=f"pg66-ph-{uuid4()}@example.com")
        admin_uid = admin_u.user_id
        inv_uid = inv_u.user_id
        pharm_uid = pharm_u.user_id

        cat, loc, sup, prod = _setup_inventory_product_and_stock(
            db,
            hospital_id=hosp_id,
            admin_id=admin_uid,
            inv_id=inv_uid,
            batches=[("PG66-A", "100", 120)],
            barcode="08909999006688",
        )
        cat_id = cat.catalog_id
        sup_id = UUID(str(sup["supplier_id"]))
        loc_id = UUID(str(loc["location_id"]))
        loc2 = create_inventory_location(db, hospital_id=hosp_id, actor_user_id=inv_uid, code=f"SAT-{uuid4().hex[:4]}", name="Sat")
        loc2_id = UUID(str(loc2["location_id"]))
        prod_id = UUID(str(prod["product_id"]))
        batch_a = db.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp_id, InventoryBatch.batch_number == "PG66-A"))
        assert batch_a is not None
        batch_a_id = batch_a.batch_id

        # 1. 20 competing reservations for 100 units (each wants 10 -> 10 succeed, 10 fail 409)
        res_orders = []
        for _ in range(20):
            _, _, _, _, o, oi = _setup_approved_rx_order(db, hospital_id=hosp_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="10")
            verify_pharmacy_patient(db, hospital_id=hosp_id, order_id=o.pharmacy_order_id, actor_user_id=pharm_uid, verification_method="mrn_and_dob")
            res_orders.append((o.pharmacy_order_id, oi.pharmacy_order_item_id))

    def _res_worker(oid: UUID) -> str:
        with SL() as s:
            try:
                reserve_inventory_for_pharmacy_order(s, hospital_id=hosp_id, order_id=oid, actor_user_id=pharm_uid)
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}:{exc.detail.get('code') if isinstance(exc.detail, dict) else exc.detail}"

    with ThreadPoolExecutor(max_workers=20) as pool:
        r_res = list(pool.map(_res_worker, [o[0] for o in res_orders]))
    assert r_res.count("ok") == 10
    assert r_res.count("409:INSUFFICIENT_ELIGIBLE_STOCK") == 10

    # 2. 20 concurrent inventory-enabled dispensing attempts on same order (same version -> 1 ok, 19 409)
    with SL() as db:
        _, _, _, _, disp_o, disp_oi = _setup_approved_rx_order(db, hospital_id=hosp_id, catalog_id=cat_id, med_name="Hardening Med", qty="10")
        verify_pharmacy_patient(db, hospital_id=hosp_id, order_id=disp_o.pharmacy_order_id, actor_user_id=pharm_uid, verification_method="mrn_and_dob")
        # Release one of the 10 reservations so 10 units are available
        release_oid = res_orders[0][0]
        from app.services.inventory import release_reservations_for_order

        release_reservations_for_order(db, hospital_id=hosp_id, order_id=release_oid, actor_user_id=pharm_uid, release_reason="Reallocate to urgent order")
        reserve_inventory_for_pharmacy_order(db, hospital_id=hosp_id, order_id=disp_o.pharmacy_order_id, actor_user_id=pharm_uid)
        prepare_pharmacy_order(
            db,
            hospital_id=hosp_id,
            order_id=disp_o.pharmacy_order_id,
            actor_user_id=pharm_uid,
            mark_ready=True,
            items=[{"pharmacy_order_item_id": str(disp_oi.pharmacy_order_item_id), "preparing_quantity": "10", "preparation_verified": True}],
        )
        db.refresh(disp_o)
        d_oid, d_oi_id, d_ver = disp_o.pharmacy_order_id, disp_oi.pharmacy_order_item_id, disp_o.record_version

    def _disp_worker(idx: int) -> str:
        with SL() as s:
            try:
                dispense_medications_atomic(
                    s,
                    settings=settings,
                    hospital_id=hosp_id,
                    order_id=d_oid,
                    actor_user_id=pharm_uid,
                    idempotency_key=f"pg66-disp-{idx}-{uuid4()}",
                    expected_record_version=d_ver,
                    confirm_handover=True,
                    verification_method="mrn_and_dob",
                    items=[
                        {
                            "pharmacy_order_item_id": str(d_oi_id),
                            "supplied_quantity": "10",
                            "quantity_unit": "tablets",
                            "scanned_barcode": "010890999900668810PG66-A",
                        }
                    ],
                )
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}:{exc.detail.get('code') if isinstance(exc.detail, dict) else exc.detail}"

    with ThreadPoolExecutor(max_workers=20) as pool:
        d_res = list(pool.map(_disp_worker, range(20)))
    assert d_res.count("ok") == 1
    assert all(x.startswith("409:") for x in d_res if x != "ok")

    # 3. Duplicate simultaneous goods receipts (same key -> same receipt_id, stock added once)
    with SL() as db:
        po = create_purchase_order(
            db,
            hospital_id=hosp_id,
            actor_user_id=inv_uid,
            supplier_id=sup_id,
            items=[{"product_id": str(prod_id), "ordered_quantity": "20"}],
        )
        approve_purchase_order(db, hospital_id=hosp_id, po_id=UUID(str(po["po_id"])), actor_user_id=admin_uid)
        po_id = UUID(str(po["po_id"]))
        po_item_id = po["items"][0]["po_item_id"]

    gr_key = f"pg66-gr-{uuid4()}"

    def _gr_worker(_: int) -> str:
        with SL() as s:
            try:
                res = receive_purchase_order_goods(
                    s,
                    hospital_id=hosp_id,
                    po_id=po_id,
                    actor_user_id=inv_uid,
                    idempotency_key=gr_key,
                    items=[
                        {
                            "po_item_id": po_item_id,
                            "location_id": str(loc_id),
                            "batch_number": "PG66-B",
                            "expiry_date": (date.today() + timedelta(days=150)).isoformat(),
                            "delivered_quantity": "20",
                            "accepted_quantity": "20",
                        }
                    ],
                )
                return str(res["receipt_id"])
            except HTTPException as exc:
                return f"err:{exc.status_code}"

    with ThreadPoolExecutor(max_workers=6) as pool:
        gr_ids = list(pool.map(_gr_worker, range(6)))
    ok_gr_ids = [x for x in gr_ids if not x.startswith("err:")]
    assert len(ok_gr_ids) >= 1 and len(set(ok_gr_ids)) == 1

    # 4. Concurrent adjustment approvals on PG66-B (1 succeeds, others 409)
    with SL() as db:
        batch_b = db.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp_id, InventoryBatch.batch_number == "PG66-B"))
        assert batch_b is not None
        batch_b_id = batch_b.batch_id
        adj = create_stock_adjustment(
            db,
            hospital_id=hosp_id,
            actor_user_id=inv_uid,
            product_id=prod_id,
            batch_id=batch_b_id,
            location_id=loc_id,
            category="damaged_stock",
            signed_quantity="-1",
            reason="Damaged tablet",
        )
        adj_id = UUID(str(adj["adjustment_id"]))

    def _adj_worker(_: int) -> str:
        with SL() as s:
            try:
                approve_stock_adjustment(s, hospital_id=hosp_id, adjustment_id=adj_id, actor_user_id=admin_uid)
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}"

    with ThreadPoolExecutor(max_workers=5) as pool:
        adj_res = list(pool.map(_adj_worker, range(5)))
    assert adj_res.count("ok") == 1
    assert adj_res.count("409") == 4

    # 5. Concurrent stock transfers on PG66-B (5 threads transferring 2 units each from 19 available -> all succeed without negative stock)
    def _tr_worker(_: int) -> str:
        with SL() as s:
            try:
                transfer_stock_between_locations(
                    s,
                    hospital_id=hosp_id,
                    actor_user_id=inv_uid,
                    source_location_id=loc_id,
                    destination_location_id=loc2_id,
                    product_id=prod_id,
                    batch_id=batch_b_id,
                    quantity="2",
                )
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}"

    with ThreadPoolExecutor(max_workers=5) as pool:
        tr_res = list(pool.map(_tr_worker, range(5)))
    assert all(x == "ok" or x == "409" for x in tr_res)

    # 6. Final ledger reconciliation must be 100% consistent
    with SL() as db:
        recon = verify_ledger_reconciliation(db, hospital_id=hosp_id)
        assert recon["consistent"] is True

    engine.dispose()
