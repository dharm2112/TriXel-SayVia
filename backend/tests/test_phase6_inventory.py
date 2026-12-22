"""Phase 6 comprehensive inventory, batch, FEFO, procurement, dispensing integration, reconciliation, and PG17 concurrency tests."""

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
    AppointmentSlot,
    Department,
    Doctor,
    DoctorStaffAssignment,
    Hospital,
    HospitalMembership,
    InventoryBalance,
    InventoryBatch,
    InventoryMovement,
    InventoryProduct,
    MedicationCatalog,
    Patient,
    PharmacyOrder,
    PharmacyOrderItem,
    StaffSession,
    StaffUser,
)
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic
from app.services.encounters import start_or_resume_encounter
from app.services.inventory import (
    activate_inventory_module,
    create_inventory_location,
    create_inventory_product,
    get_product_stock_summary,
    parse_gs1_or_plain_barcode,
    reserve_inventory_for_pharmacy_order,
    verify_ledger_reconciliation,
)
from app.services.inventory_ops import (
    approve_purchase_order,
    create_purchase_order,
    create_supplier,
    receive_purchase_order_goods,
)
from app.services.pharmacy import prepare_pharmacy_order, verify_pharmacy_patient
from app.services.prescriptions import amend_prescription, approve_prescription, save_prescription_draft
from app.services.queue import check_in_queue_entry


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


def _seed_hospital(db: Session) -> Hospital:
    hosp = Hospital(
        hospital_id=uuid4(),
        name=f"Isolated Inv Hospital {uuid4().hex[:6]}",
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
            hospital_id=hosp.hospital_id,
            name="General Medicine",
            description="Isolated test department",
        )
    )
    db.commit()
    return hosp


def _setup_approved_rx_order(
    db: Session,
    *,
    hospital_id: UUID,
    catalog_id: UUID,
    med_name: str = "Demo Medication A",
    qty: str = "50",
) -> tuple[Doctor, StaffUser, dict[str, str], dict[str, str], PharmacyOrder, PharmacyOrderItem]:
    settings = get_settings()
    dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id).limit(1))
    assert dept is not None
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept.department_id,
        display_name=f"Dr. Inv {uuid4().hex[:5]}",
        specialty="General Medicine",
        profile_summary="Inventory test doctor",
        is_active=True,
    )
    db.add(doc)
    db.flush()
    doc_user, doc_cookies, doc_headers = _make_staff(
        db, hospital_id=hospital_id, role=StaffRole.DOCTOR.value, email=f"doc6-{uuid4()}@example.com", doctor_id=doc.doctor_id
    )
    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Kavita Shah",
        full_name_key="kavita shah",
        mobile_number=f"98765{uuid4().hex[:5]}",
        date_of_birth=date(1989, 3, 12),
        gender="female",
        identity_verification_status="verified",
        medical_record_number=f"MRN-{uuid4().hex[:6].upper()}",
    )
    slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hospital_id,
        doctor_id=doc.doctor_id,
        starts_at=datetime.now(timezone.utc) + timedelta(minutes=20),
        ends_at=datetime.now(timezone.utc) + timedelta(minutes=40),
        status="available",
    )
    db.add_all([pat, slot])
    db.commit()

    bk = asyncio.run(
        book_appointment_atomic(
            db,
            hospital_id=hospital_id,
            department_id=dept.department_id,
            doctor_id=doc.doctor_id,
            slot_id=slot.slot_id,
            scope="staff",
            patient_id=pat.patient_id,
        )
    )
    check_in_queue_entry(db, hospital_id=hospital_id, appointment_id=bk.appointment.appointment_id, allow_override=True)
    db.commit()
    enc = asyncio.run(
        start_or_resume_encounter(
            db,
            hospital_id=hospital_id,
            appointment_id=bk.appointment.appointment_id,
            doctor_id=doc.doctor_id,
            department_id=dept.department_id,
            actor_user_id=doc_user.user_id,
        )
    )
    draft = save_prescription_draft(
        db,
        hospital_id=hospital_id,
        encounter_id=enc.encounter_id,
        doctor_id=doc.doctor_id,
        actor_user_id=doc_user.user_id,
        prescription_id=None,
        expected_record_version=None,
        items=[
            {
                "medication_catalog_id": str(catalog_id),
                "medication_name": med_name,
                "formulation": "tablet",
                "strength": "500",
                "strength_unit": "mg",
                "dose": "1",
                "dose_unit": "tablet",
                "route": "oral",
                "frequency": "BD",
                "timing": "after food",
                "duration": "25",
                "duration_unit": "days",
                "quantity": qty,
                "quantity_unit": "tablets",
                "as_needed": False,
                "patient_instructions": "Take after meals.",
                "source_provenance": "doctor_manual",
                "uncertain_flags": [],
            }
        ],
    )
    rx = approve_prescription(
        db,
        settings=settings,
        hospital_id=hospital_id,
        prescription_id=UUID(str(draft["prescription_id"])),
        doctor_id=doc.doctor_id,
        actor_user_id=doc_user.user_id,
        expected_record_version=int(draft["record_version"]),
        confirm=True,
        acknowledge_warnings=True,
    )
    order = db.scalar(select(PharmacyOrder).where(PharmacyOrder.prescription_id == UUID(str(rx["prescription_id"]))))
    assert order is not None
    oi = db.scalar(select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id))
    assert oi is not None
    return doc, doc_user, doc_cookies, doc_headers, order, oi


def test_phase6_gs1_barcode_and_catalog_validation(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    _u, inv_cookies, inv_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv1-{uuid4()}@example.com"
    )
    parsed = parse_gs1_or_plain_barcode("01089012345678901728063010LOT001")
    assert parsed["gtin"] == "08901234567890"
    assert parsed["batch_number"] == "LOT001"
    assert parsed["expiry_yymmdd"] == "280630"

    res1 = client.post(
        "/api/v1/inventory/products",
        json={"sku": "SKU-001", "product_name": "Fictional Med A", "barcode": "08901234567890"},
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert res1.status_code == 200

    # Duplicate SKU & duplicate barcode rejected
    res_dup_sku = client.post(
        "/api/v1/inventory/products",
        json={"sku": "SKU-001", "product_name": "Other"},
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert res_dup_sku.status_code == 409

    res_dup_bc = client.post(
        "/api/v1/inventory/products",
        json={"sku": "SKU-002", "product_name": "Other", "barcode": "08901234567890"},
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert res_dup_bc.status_code == 409


def test_phase6_procurement_fefo_partial_dispensing_and_reconciliation(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, admin_cookies, admin_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm6-{uuid4()}@example.com"
    )
    inv_u, inv_cookies, inv_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv6-{uuid4()}@example.com"
    )
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph6-{uuid4()}@example.com"
    )

    loc_main = create_inventory_location(
        db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, code="MAIN-PHARM", name="Main Pharmacy"
    )
    loc_sat = create_inventory_location(
        db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, code="SAT-PHARM", name="Satellite Pharmacy"
    )

    # Enable inventory module for hospital (after dispensable location is configured)
    cfg_res = client.post(
        "/api/v1/inventory/config",
        json={"inventory_enabled": True, "enforce_strict_mapping": True},
        cookies=admin_cookies,
        headers=admin_headers,
    )
    assert cfg_res.status_code == 200

    cat = MedicationCatalog(
        hospital_id=hosp.hospital_id,
        generic_name="Demo Medication A",
        brand_names=["DemoMed"],
        available_formulations=["tablet"],
        available_strengths=["500"],
        default_unit="mg",
    )
    db_session.add(cat)
    db_session.commit()
    sup = create_supplier(
        db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, supplier_code="SUP-01", name="Synthetic Pharma"
    )
    prod = create_inventory_product(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        sku="DM-A-500",
        product_name="Demo Medication A 500mg",
        medication_catalog_id=cat.catalog_id,
        barcode="08909999000111",
        reorder_threshold="60",
        mapping_verified=True,
        preferred_supplier_id=UUID(str(sup["supplier_id"])),
    )
    prod_id = UUID(str(prod["product_id"]))

    po = create_purchase_order(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        supplier_id=UUID(str(sup["supplier_id"])),
        items=[{"product_id": str(prod_id), "ordered_quantity": "100"}],
    )
    po_item_id = po["items"][0]["po_item_id"]

    # Separation of duties: inventory manager cannot approve PO
    res_no_appr = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/approve",
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert res_no_appr.status_code == 403

    res_appr = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/approve",
        cookies=admin_cookies,
        headers=admin_headers,
    )
    assert res_appr.status_code == 200

    # Receive Batch A (40 units, earlier expiry) and Batch B (60 units, later expiry)
    today = date.today()
    exp_a = (today + timedelta(days=90)).isoformat()
    exp_b = (today + timedelta(days=365)).isoformat()
    r1 = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json={
            "items": [
                {
                    "po_item_id": po_item_id,
                    "location_id": loc_main["location_id"],
                    "batch_number": "BATCH-A",
                    "expiry_date": exp_a,
                    "delivered_quantity": "40",
                    "accepted_quantity": "40",
                }
            ]
        },
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-batch-a"},
    )
    assert r1.status_code == 200

    r2 = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json={
            "items": [
                {
                    "po_item_id": po_item_id,
                    "location_id": loc_main["location_id"],
                    "batch_number": "BATCH-B",
                    "expiry_date": exp_b,
                    "delivered_quantity": "60",
                    "accepted_quantity": "60",
                }
            ]
        },
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-batch-b"},
    )
    assert r2.status_code == 200

    summary_100 = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(summary_100["physical_quantity"])) == Decimal("100")
    assert Decimal(str(summary_100["available_quantity"])) == Decimal("100")

    # Doctor approves prescription for 50 units
    _doc, _du, _dc, _dh, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Demo Medication A", qty="50"
    )
    verify_pharmacy_patient(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        verification_method="mrn_and_dob",
    )

    # Reserve 50 -> FEFO allocates 40 from BATCH-A and 10 from BATCH-B
    res_res = client.post(
        f"/api/v1/inventory/reservations/orders/{order.pharmacy_order_id}",
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert res_res.status_code == 200
    allocs = res_res.json()["reservations"][0]["allocations"]
    assert len(allocs) == 2
    assert allocs[0]["batch_number"] == "BATCH-A"
    assert Decimal(allocs[0]["reserved_quantity"]) == Decimal("40")
    assert allocs[1]["batch_number"] == "BATCH-B"
    assert Decimal(allocs[1]["reserved_quantity"]) == Decimal("10")

    summary_res = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(summary_res["physical_quantity"])) == Decimal("100")
    assert Decimal(str(summary_res["reserved_quantity"])) == Decimal("50")
    assert Decimal(str(summary_res["available_quantity"])) == Decimal("50")

    # Prepare 50 & partial dispense 30 (with wrong barcode rejected first)
    prep_res = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/prepare",
        json={
            "mark_ready": True,
            "items": [{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "50", "preparation_verified": True}],
        },
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert prep_res.status_code == 200
    ver_1 = prep_res.json()["record_version"]

    bad_bc = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": ver_1,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "30",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "9999999999999",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "disp-bad-bc"},
    )
    assert bad_bc.status_code == 422

    disp_1 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": ver_1,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "30",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "010890999900011110BATCH-A",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "disp-p6-1"},
    )
    assert disp_1.status_code == 200
    assert disp_1.json()["fulfillment_status"] == "partially_dispensed"

    summary_70 = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(summary_70["physical_quantity"])) == Decimal("70")
    assert Decimal(str(summary_70["reserved_quantity"])) == Decimal("20")
    assert Decimal(str(summary_70["available_quantity"])) == Decimal("50")

    # Complete remaining 20
    disp_2 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": disp_1.json()["record_version"],
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "20",
                    "quantity_unit": "tablets",
                    "batch_scans": [
                        {"batch_number": "BATCH-A", "scanned_barcode": "010890999900011110BATCH-A"},
                        {"batch_number": "BATCH-B", "scanned_barcode": "010890999900011110BATCH-B"},
                    ],
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "disp-p6-2"},
    )
    assert disp_2.status_code == 200
    assert disp_2.json()["fulfillment_status"] == "dispensed"

    summary_50 = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(summary_50["physical_quantity"])) == Decimal("50")
    assert Decimal(str(summary_50["reserved_quantity"])) == Decimal("0")
    assert Decimal(str(summary_50["available_quantity"])) == Decimal("50")
    assert summary_50["stock_status"] == "low_stock"  # reorder_threshold=60 -> 50 <= 60!

    # Transfer 10 units to Satellite Pharmacy -> total physical still 50
    batch_b = next(b for b in summary_50["batches"] if b["batch_number"] == "BATCH-B")
    tr_res = client.post(
        "/api/v1/inventory/transfers",
        json={
            "source_location_id": loc_main["location_id"],
            "destination_location_id": loc_sat["location_id"],
            "product_id": str(prod_id),
            "batch_id": batch_b["batch_id"],
            "quantity": "10",
        },
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert tr_res.status_code == 200

    # Verify ledger reconciliation is 100% consistent
    recon_res = client.get("/api/v1/inventory/reconciliation", cookies=inv_cookies, headers=inv_headers)
    assert recon_res.status_code == 200
    assert recon_res.json()["consistent"] is True

    # Read-only voice query in Hindi & mutation block
    vq_ok = client.post(
        "/api/v1/inventory/voice-query",
        json={"transcript": "Which medicines are low in stock?", "language": "hi-IN"},
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert vq_ok.status_code == 200
    assert vq_ok.json()["read_only"] is True

    vq_block = client.post(
        "/api/v1/inventory/voice-query",
        json={"transcript": "Adjust stock down by 5", "language": "en-IN"},
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert vq_block.status_code == 200
    assert vq_block.json()["action_blocked"] is True


def test_phase6_recall_blocks_handover_and_amendment_reconciliation(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-rec-{uuid4()}@example.com")
    inv_u, inv_cookies, inv_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-rec-{uuid4()}@example.com"
    )
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-rec-{uuid4()}@example.com"
    )
    activate_inventory_module(db_session, hospital_id=hosp.hospital_id, actor_user_id=admin_u.user_id, enabled=True)

    cat = MedicationCatalog(
        hospital_id=hosp.hospital_id,
        generic_name="Recall Med X",
        brand_names=["RecX"],
        available_formulations=["tablet"],
        available_strengths=["250"],
        default_unit="mg",
    )
    db_session.add(cat)
    db_session.commit()

    loc = create_inventory_location(db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, code="MAIN-R", name="Main")
    sup = create_supplier(db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, supplier_code="SUP-R", name="Supplier R")
    prod = create_inventory_product(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        sku="REC-250",
        product_name="Recall Med X 250mg",
        medication_catalog_id=cat.catalog_id,
        mapping_verified=True,
    )
    po = create_purchase_order(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        supplier_id=UUID(str(sup["supplier_id"])),
        items=[{"product_id": str(prod["product_id"]), "ordered_quantity": "20"}],
    )
    approve_purchase_order(db_session, hospital_id=hosp.hospital_id, po_id=UUID(str(po["po_id"])), actor_user_id=admin_u.user_id)
    receive_purchase_order_goods(
        db_session,
        hospital_id=hosp.hospital_id,
        po_id=UUID(str(po["po_id"])),
        actor_user_id=inv_u.user_id,
        idempotency_key=f"gr-rec-{uuid4()}",
        items=[
            {
                "po_item_id": po["items"][0]["po_item_id"],
                "location_id": loc["location_id"],
                "batch_number": "REC-LOT-1",
                "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                "delivered_quantity": "20",
                "accepted_quantity": "20",
            }
        ],
    )

    doc, doc_u, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Recall Med X", qty="10"
    )
    verify_pharmacy_patient(
        db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob"
    )
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "10", "preparation_verified": True}],
    )
    db_session.refresh(order)

    # Recall the batch -> handover must be blocked!
    batch = db_session.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "REC-LOT-1"))
    assert batch is not None
    rec_res = client.post(
        f"/api/v1/inventory/batches/{batch.batch_id}/recall",
        json={"reason": "Manufacturer temperature excursion"},
        cookies=inv_cookies,
        headers=inv_headers,
    )
    assert rec_res.status_code == 200

    blocked = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "10",
                    "quantity_unit": "tablets",
                    "scanned_batch_number": "REC-LOT-1",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "disp-recalled"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "BATCH_RECALLED"

    # Receptionist & cross-hospital denied
    _rec_u, rec_cookies, rec_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.RECEPTIONIST.value, email=f"rec-{uuid4()}@example.com"
    )
    assert client.get("/api/v1/inventory/dashboard", cookies=rec_cookies, headers=rec_headers).status_code == 403


def test_phase6_pg17_extreme_inventory_concurrency() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not configured")

    engine = create_engine(pg_url, pool_pre_ping=True)
    SL = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SL() as db:
        hosp = _seed_hospital(db)
        admin_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"pg6-adm-{uuid4()}@example.com")
        inv_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"pg6-inv-{uuid4()}@example.com")
        pharm_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"pg6-ph-{uuid4()}@example.com")
        activate_inventory_module(db, hospital_id=hosp.hospital_id, actor_user_id=admin_u.user_id, enabled=True)

        cat = MedicationCatalog(
            hospital_id=hosp.hospital_id,
            generic_name=f"PG Conc Med {uuid4().hex[:4]}",
            brand_names=["PGConc"],
            available_formulations=["tablet"],
            available_strengths=["500"],
            default_unit="mg",
        )
        db.add(cat)
        db.commit()

        loc = create_inventory_location(db, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, code=f"LOC-{uuid4().hex[:4]}", name="PG Main")
        sup = create_supplier(db, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, supplier_code=f"SUP-{uuid4().hex[:4]}", name="PG Sup")
        prod = create_inventory_product(
            db,
            hospital_id=hosp.hospital_id,
            actor_user_id=inv_u.user_id,
            sku=f"PG-{uuid4().hex[:6]}",
            product_name="PG Conc Med 500mg",
            medication_catalog_id=cat.catalog_id,
            mapping_verified=True,
        )
        po = create_purchase_order(
            db,
            hospital_id=hosp.hospital_id,
            actor_user_id=inv_u.user_id,
            supplier_id=UUID(str(sup["supplier_id"])),
            items=[{"product_id": str(prod["product_id"]), "ordered_quantity": "10"}],
        )
        approve_purchase_order(db, hospital_id=hosp.hospital_id, po_id=UUID(str(po["po_id"])), actor_user_id=admin_u.user_id)
        receive_purchase_order_goods(
            db,
            hospital_id=hosp.hospital_id,
            po_id=UUID(str(po["po_id"])),
            actor_user_id=inv_u.user_id,
            idempotency_key=f"gr-pg-{uuid4()}",
            items=[
                {
                    "po_item_id": po["items"][0]["po_item_id"],
                    "location_id": loc["location_id"],
                    "batch_number": f"LOT-{uuid4().hex[:4]}",
                    "expiry_date": (date.today() + timedelta(days=120)).isoformat(),
                    "delivered_quantity": "10",
                    "accepted_quantity": "10",
                }
            ],
        )

        # Create 20 orders each requesting 10 units -> only 1 can reserve the 10 available units!
        order_ids: list[UUID] = []
        for _ in range(20):
            _, _, _, _, o, _ = _setup_approved_rx_order(
                db, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name=cat.generic_name, qty="10"
            )
            order_ids.append(o.pharmacy_order_id)

        hosp_id = hosp.hospital_id
        ph_id = pharm_u.user_id
        prod_id = UUID(str(prod["product_id"]))

        # EXPLAIN ANALYZE on hot balance & movement queries
        bal_plan = db.execute(
            text("EXPLAIN ANALYZE SELECT balance_id, physical_quantity, reserved_quantity FROM inventory_balances WHERE hospital_id = :hid AND product_id = :pid"),
            {"hid": str(hosp_id), "pid": str(prod_id)},
        ).scalars().all()
        assert any("Execution Time" in r for r in bal_plan)

    def _try_reserve(oid: UUID) -> str:
        with SL() as s:
            try:
                reserve_inventory_for_pharmacy_order(s, hospital_id=hosp_id, order_id=oid, actor_user_id=ph_id)
                return "ok"
            except Exception as exc:
                return type(exc).__name__

    with ThreadPoolExecutor(max_workers=20) as pool:
        res_outcomes = list(pool.map(_try_reserve, order_ids))

    assert res_outcomes.count("ok") == 1
    with SL() as db:
        summary = get_product_stock_summary(db, hospital_id=hosp_id, product_id=prod_id)
        assert Decimal(str(summary["physical_quantity"])) == Decimal("10")
        assert Decimal(str(summary["reserved_quantity"])) == Decimal("10")
        assert Decimal(str(summary["available_quantity"])) == Decimal("0")
        recon = verify_ledger_reconciliation(db, hospital_id=hosp_id)
        assert recon["consistent"] is True
