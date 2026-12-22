"""Phase 6.5 hardening tests: reservation expiration, strict barcode verification, idempotency, reconciliation, rollback, operations, voice, and PG17 concurrency."""

from __future__ import annotations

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
    AuditEvent,
    DispenseBatchAllocation,
    InventoryBalance,
    InventoryBatch,
    InventoryMovement,
    InventoryReservation,
    MedicationCatalog,
    PharmacyDispense,
)
from app.services.inventory import (
    activate_inventory_module,
    create_inventory_location,
    create_inventory_product,
    expire_stale_reservations,
    get_cutover_readiness,
    get_product_stock_summary,
    release_reservations_for_order,
    renew_reservation_for_pharmacy_order,
    reserve_inventory_for_pharmacy_order,
    verify_ledger_reconciliation,
)
from app.services.inventory_ops import (
    approve_purchase_order,
    create_purchase_order,
    create_stock_adjustment,
    create_supplier,
    issue_batch_recall,
    receive_purchase_order_goods,
    record_quarantine_disposition,
    reject_stock_adjustment,
)
from app.services.inventory_voice import handle_authorized_inventory_voice_query
from app.services.pharmacy import dispense_medications_atomic, prepare_pharmacy_order, verify_pharmacy_patient
from tests.test_phase6_inventory import _make_staff, _seed_hospital, _setup_approved_rx_order


def _setup_inventory_product_and_stock(
    db: Session,
    *,
    hospital_id: UUID,
    admin_id: UUID,
    inv_id: UUID,
    batches: list[tuple[str, str, int]],
    barcode: str = "08909999000222",
    requires_batch_tracking: bool = True,
) -> tuple[MedicationCatalog, dict[str, object], dict[str, object], dict[str, object]]:
    activate_inventory_module(
        db,
        hospital_id=hospital_id,
        actor_user_id=admin_id,
        enabled=True,
        enforce_strict_mapping=True,
        require_barcode_on_dispense=True,
    )
    cat = MedicationCatalog(
        hospital_id=hospital_id,
        generic_name="Hardening Med",
        brand_names=["HardMed"],
        available_formulations=["tablet"],
        available_strengths=["500"],
        default_unit="mg",
    )
    db.add(cat)
    db.commit()

    loc = create_inventory_location(db, hospital_id=hospital_id, actor_user_id=inv_id, code=f"MAIN-{str(uuid4())[:4]}", name="Main")
    sup = create_supplier(db, hospital_id=hospital_id, actor_user_id=inv_id, supplier_code=f"SUP-{str(uuid4())[:4]}", name="Sup")
    prod = create_inventory_product(
        db,
        hospital_id=hospital_id,
        actor_user_id=inv_id,
        sku=f"SKU-{str(uuid4())[:6]}",
        product_name="Hardening Med 500mg",
        medication_catalog_id=cat.catalog_id,
        barcode=barcode,
        requires_batch_tracking=requires_batch_tracking,
        mapping_verified=True,
        preferred_supplier_id=UUID(str(sup["supplier_id"])),
    )
    total_qty = sum(Decimal(q) for _, q, _ in batches)
    po = create_purchase_order(
        db,
        hospital_id=hospital_id,
        actor_user_id=inv_id,
        supplier_id=UUID(str(sup["supplier_id"])),
        items=[{"product_id": str(prod["product_id"]), "ordered_quantity": str(total_qty)}],
    )
    approve_purchase_order(db, hospital_id=hospital_id, po_id=UUID(str(po["po_id"])), actor_user_id=admin_id)
    for b_no, qty, exp_days in batches:
        receive_purchase_order_goods(
            db,
            hospital_id=hospital_id,
            po_id=UUID(str(po["po_id"])),
            actor_user_id=inv_id,
            idempotency_key=f"gr-{b_no}-{uuid4()}",
            items=[
                {
                    "po_item_id": po["items"][0]["po_item_id"],
                    "location_id": loc["location_id"],
                    "batch_number": b_no,
                    "expiry_date": (date.today() + timedelta(days=exp_days)).isoformat(),
                    "delivered_quantity": qty,
                    "accepted_quantity": qty,
                }
            ],
        )
    return cat, loc, sup, prod


def test_phase6_5_reservation_expiration_lifecycle(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-exp-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-exp-{uuid4()}@example.com")
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-exp-{uuid4()}@example.com"
    )

    cat, _, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("EXP-A", "100", 120)],
        barcode="08909999000333",
    )
    prod_id = UUID(str(prod["product_id"]))

    _, _, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="80"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "80", "preparation_verified": True}],
    )
    db_session.refresh(order)

    # Dispense 30 -> Physical=70, Reserved=50, Available=20
    d1 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "30",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "010890999900033310EXP-A",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "exp-disp-1"},
    )
    assert d1.status_code == 200
    s1 = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(s1["physical_quantity"])) == Decimal("70")
    assert Decimal(str(s1["reserved_quantity"])) == Decimal("50")
    assert Decimal(str(s1["available_quantity"])) == Decimal("20")

    # Force expiration -> expire_stale_reservations releases remaining 50 without touching physical 70
    res_row = db_session.scalar(select(InventoryReservation).where(InventoryReservation.pharmacy_order_id == order.pharmacy_order_id))
    assert res_row is not None
    res_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    exp_out = expire_stale_reservations(db_session, hospital_id=hosp.hospital_id, commit=True)
    assert exp_out["expired_reservations"] == 1
    assert exp_out["released_items"] == 1

    # Idempotent re-run does nothing
    exp_out_2 = expire_stale_reservations(db_session, hospital_id=hosp.hospital_id, commit=True)
    assert exp_out_2["expired_reservations"] == 0

    s2 = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(s2["physical_quantity"])) == Decimal("70")
    assert Decimal(str(s2["reserved_quantity"])) == Decimal("0")
    assert Decimal(str(s2["available_quantity"])) == Decimal("70")

    # Expired reservation cannot be dispensed
    db_session.refresh(order)
    d2 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "10",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "010890999900033310EXP-A",
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "exp-disp-2"},
    )
    assert d2.status_code == 409
    assert d2.json()["detail"]["code"] == "RESERVATION_EXPIRED"

    # Create a new order for 40 units (using freed 70 stock) and test manual release requires reason >= 5 chars
    _, _, _, _, order2, _ = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="40"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order2.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order2.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    bad_rel = client.post(
        f"/api/v1/inventory/reservations/orders/{order2.pharmacy_order_id}/release",
        json={"reason": "no"},
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert bad_rel.status_code == 422

    ok_rel = client.post(
        f"/api/v1/inventory/reservations/orders/{order2.pharmacy_order_id}/release",
        json={"reason": "Patient requested cancellation at counter"},
        cookies=pharm_cookies,
        headers=pharm_headers,
    )
    assert ok_rel.status_code == 200
    assert ok_rel.json()["released_count"] == 1
    assert verify_ledger_reconciliation(db_session, hospital_id=hosp.hospital_id)["consistent"] is True


def test_phase6_5_strict_barcode_verification_and_override(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, admin_cookies, admin_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-bc-{uuid4()}@example.com"
    )
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-bc-{uuid4()}@example.com")
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-bc-{uuid4()}@example.com"
    )

    cat, _, _, _ = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("LOT-A", "15", 60), ("LOT-B", "25", 120)],
        barcode="08909999000444",
    )
    _, _, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="20"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "20", "preparation_verified": True}],
    )
    db_session.refresh(order)

    def _attempt(item_payload: dict[str, object], *, cookies=pharm_cookies, headers=pharm_headers):
        return client.post(
            f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
            json={
                "expected_record_version": order.record_version,
                "confirm_handover": True,
                "items": [{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "supplied_quantity": "20", "quantity_unit": "tablets", **item_payload}],
            },
            cookies=cookies,
            headers={**headers, "Idempotency-Key": f"bc-{uuid4()}"},
        )

    # 1. Missing barcode
    r_missing = _attempt({})
    assert r_missing.status_code == 422
    assert r_missing.json()["detail"]["code"] == "BARCODE_SCAN_REQUIRED"

    # 2. Unknown / wrong product barcode
    r_wrong = _attempt({"scanned_barcode": "9999999999999"})
    assert r_wrong.status_code == 422
    assert r_wrong.json()["detail"]["code"] == "BARCODE_MISMATCH"

    # 3. Product-only barcode when batch tracking is required
    r_prod_only = _attempt({"scanned_barcode": "08909999000444"})
    assert r_prod_only.status_code == 422
    assert r_prod_only.json()["detail"]["code"] == "BATCH_SCAN_REQUIRED"

    # 4. Conflicting GS1 lot vs scanned_batch_number
    r_conflict = _attempt({"scanned_barcode": "010890999900044410LOT-A", "scanned_batch_number": "LOT-B"})
    assert r_conflict.status_code == 422
    assert r_conflict.json()["detail"]["code"] == "BATCH_SCAN_MISMATCH"

    # 5. Incomplete multi-batch scan (20 units uses 15 LOT-A + 5 LOT-B; scanning only LOT-B fails!)
    r_incomplete = _attempt({"scanned_barcode": "010890999900044410LOT-B"})
    assert r_incomplete.status_code == 422

    # 6. Pharmacist without inventory:barcode:override cannot override
    r_unauth_ovr = _attempt({"barcode_override_reason": "Damaged label on blister pack"})
    assert r_unauth_ovr.status_code == 403
    assert r_unauth_ovr.json()["detail"]["code"] == "BARCODE_OVERRIDE_DENIED"

    # 7. Authorized barcode override (can_override_barcode=True) succeeds with reason and creates AuditEvent
    db_session.refresh(order)
    r_auth_ovr = dispense_medications_atomic(
        db_session,
        settings=get_settings(),
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=admin_u.user_id,
        idempotency_key=f"bc-ovr-{uuid4()}",
        expected_record_version=order.record_version,
        confirm_handover=True,
        verification_method="mrn_and_dob",
        can_override_barcode=True,
        items=[
            {
                "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                "supplied_quantity": "20",
                "quantity_unit": "tablets",
                "barcode_override_reason": "Damaged label verified by pharmacist and admin",
            }
        ],
    )
    assert r_auth_ovr["fulfillment_status"] == "dispensed"
    ovr_audit = db_session.scalar(select(AuditEvent).where(AuditEvent.action == "pharmacy.barcode_override"))
    assert ovr_audit is not None


def test_phase6_5_goods_receipt_idempotency_and_batch_metadata(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-gr-{uuid4()}@example.com")
    inv_u, inv_cookies, inv_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-gr-{uuid4()}@example.com"
    )
    cat, loc, sup, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("META-LOT", "10", 100)],
        barcode="08909999000555",
    )
    po = create_purchase_order(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        supplier_id=UUID(str(sup["supplier_id"])),
        items=[{"product_id": str(prod["product_id"]), "ordered_quantity": "30"}],
    )
    approve_purchase_order(db_session, hospital_id=hosp.hospital_id, po_id=UUID(str(po["po_id"])), actor_user_id=admin_u.user_id)

    payload_1 = {
        "items": [
            {
                "po_item_id": po["items"][0]["po_item_id"],
                "location_id": loc["location_id"],
                "batch_number": "NEW-LOT-1",
                "expiry_date": (date.today() + timedelta(days=150)).isoformat(),
                "delivered_quantity": "10",
                "accepted_quantity": "10",
            }
        ]
    }
    r1 = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json=payload_1,
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-idemp-1"},
    )
    assert r1.status_code == 200

    # Same key + same payload -> identical receipt
    r1_dup = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json=payload_1,
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-idemp-1"},
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["receipt_id"] == r1.json()["receipt_id"]

    # Same key + different payload -> 409 IDEMPOTENCY_KEY_CONFLICT
    payload_diff = {
        "items": [{**payload_1["items"][0], "accepted_quantity": "15", "delivered_quantity": "15"}]
    }
    r1_conflict = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json=payload_diff,
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-idemp-1"},
    )
    assert r1_conflict.status_code == 409
    assert r1_conflict.json()["detail"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

    # Contradictory expiry_date on existing batch META-LOT -> 409 CONTRADICTORY_BATCH_METADATA
    r_meta = client.post(
        f"/api/v1/inventory/purchase-orders/{po['po_id']}/receive",
        json={
            "items": [
                {
                    "po_item_id": po["items"][0]["po_item_id"],
                    "location_id": loc["location_id"],
                    "batch_number": "META-LOT",
                    "expiry_date": (date.today() + timedelta(days=200)).isoformat(),
                    "delivered_quantity": "5",
                    "accepted_quantity": "5",
                }
            ]
        },
        cookies=inv_cookies,
        headers={**inv_headers, "Idempotency-Key": "gr-meta-conflict"},
    )
    assert r_meta.status_code == 409
    assert r_meta.json()["detail"]["code"] == "CONTRADICTORY_BATCH_METADATA"


def test_phase6_5_bidirectional_reconciliation_and_atomic_rollback(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-rb-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-rb-{uuid4()}@example.com")
    pharm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-rb-{uuid4()}@example.com")

    cat, loc, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("RB-LOT", "40", 90)],
        barcode="08909999000666",
    )
    prod_id = UUID(str(prod["product_id"]))
    _, _, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="10"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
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

    # Inject a failure AFTER inventory deduction inside dispense_medications_atomic
    import app.services.pharmacy as pharm_svc

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated mid-commit failure")

    monkeypatch.setattr(pharm_svc, "record_audit_event", _boom)
    with pytest.raises(RuntimeError, match="Simulated mid-commit failure"):
        dispense_medications_atomic(
            db_session,
            settings=get_settings(),
            hospital_id=hosp.hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=pharm_u.user_id,
            idempotency_key="rb-key-1",
            expected_record_version=order.record_version,
            confirm_handover=True,
            verification_method="mrn_and_dob",
            items=[
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "10",
                    "quantity_unit": "tablets",
                    "scanned_barcode": "010890999900066610RB-LOT",
                }
            ],
        )
    db_session.rollback()

    # Verify zero partial state: physical=40, reserved=10, 0 DispenseBatchAllocation, 0 PharmacyDispense
    s_after = get_product_stock_summary(db_session, hospital_id=hosp.hospital_id, product_id=prod_id)
    assert Decimal(str(s_after["physical_quantity"])) == Decimal("40")
    assert Decimal(str(s_after["reserved_quantity"])) == Decimal("10")
    assert db_session.scalar(select(DispenseBatchAllocation).where(DispenseBatchAllocation.hospital_id == hosp.hospital_id)) is None
    assert db_session.scalar(select(PharmacyDispense).where(PharmacyDispense.pharmacy_order_id == order.pharmacy_order_id)) is None
    assert verify_ledger_reconciliation(db_session, hospital_id=hosp.hospital_id)["consistent"] is True

    # Bi-directional check: inject an orphan movement for another location -> caught!
    loc2 = create_inventory_location(db_session, hospital_id=hosp.hospital_id, actor_user_id=inv_u.user_id, code="ORPH-LOC", name="Orphan")
    batch = db_session.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp.hospital_id, InventoryBatch.batch_number == "RB-LOT"))
    assert batch is not None
    db_session.add(
        InventoryMovement(
            hospital_id=hosp.hospital_id,
            product_id=prod_id,
            batch_id=batch.batch_id,
            location_id=UUID(str(loc2["location_id"])),
            movement_type="adjustment_increase",
            signed_quantity=Decimal("5"),
            base_unit="tablets",
            reference_type="orphan_test",
            reference_id=uuid4(),
            reason="Orphan test",
            actor_user_id=inv_u.user_id,
        )
    )
    db_session.commit()
    rec_bad = verify_ledger_reconciliation(db_session, hospital_id=hosp.hospital_id)
    assert rec_bad["consistent"] is False
    assert any(d.get("type") == "orphan_movement_without_balance" for d in rec_bad["discrepancies"])


def test_phase6_5_operations_cutover_and_multilingual_voice(db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-op-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-op-{uuid4()}@example.com")

    cat, loc, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("OP-LOT", "20", 15)],
        barcode="08909999000777",
    )
    readiness = get_cutover_readiness(db_session, hospital_id=hosp.hospital_id)
    assert readiness["ready_for_activation"] is True

    # Adjustment rejection + separation of duties
    batch = db_session.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp.hospital_id, InventoryBatch.batch_number == "OP-LOT"))
    assert batch is not None
    adj = create_stock_adjustment(
        db_session,
        hospital_id=hosp.hospital_id,
        actor_user_id=inv_u.user_id,
        product_id=UUID(str(prod["product_id"])),
        batch_id=batch.batch_id,
        location_id=UUID(str(loc["location_id"])),
        category="damaged_stock",
        signed_quantity="-2",
        reason="Broken blister",
    )
    with pytest.raises(HTTPException) as exc_sod:
        reject_stock_adjustment(db_session, hospital_id=hosp.hospital_id, adjustment_id=UUID(str(adj["adjustment_id"])), actor_user_id=inv_u.user_id, reason="Self reject")
    assert exc_sod.value.status_code == 403

    rej = reject_stock_adjustment(db_session, hospital_id=hosp.hospital_id, adjustment_id=UUID(str(adj["adjustment_id"])), actor_user_id=admin_u.user_id, reason="Verified intact")
    assert rej["status"] == "rejected"

    # Recall quarantines stock -> quarantine disposition reduces quarantined_quantity cleanly
    issue_batch_recall(db_session, hospital_id=hosp.hospital_id, batch_id=batch.batch_id, actor_user_id=inv_u.user_id, reason="Recall test")
    disp_out = record_quarantine_disposition(
        db_session,
        hospital_id=hosp.hospital_id,
        batch_id=batch.batch_id,
        location_id=UUID(str(loc["location_id"])),
        actor_user_id=admin_u.user_id,
        disposition_type="supplier_return",
        quantity="5",
        reason="Returning 5 recalled units",
    )
    assert Decimal(str(disp_out["remaining_physical_quantity"])) == Decimal("15")
    assert verify_ledger_reconciliation(db_session, hospital_id=hosp.hospital_id)["consistent"] is True

    # Multilingual read-only voice queries + mutation blocking
    for lang, q in [
        ("en-IN", "Which batches are expiring soon?"),
        ("hi-IN", "कौन सी दवाइयाँ कम स्टॉक में हैं?"),
        ("gu-IN", "કઈ દવાઓનો સ્ટોક ઓછો છે?"),
    ]:
        res = handle_authorized_inventory_voice_query(db_session, hospital_id=hosp.hospital_id, transcript=q, language=lang)
        assert res["read_only"] is True
        assert res["action_blocked"] is False

    blocked_voice = handle_authorized_inventory_voice_query(
        db_session, hospital_id=hosp.hospital_id, transcript="Dispense 10 tablets and adjust stock", language="en-IN"
    )
    assert blocked_voice["action_blocked"] is True


def test_phase6_5_pg17_concurrency_suite() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set; skipping PG17 Phase 6.5 concurrency suite")

    engine = create_engine(pg_url, pool_size=20, max_overflow=10)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        hosp = _seed_hospital(db)
        hosp_id = hosp.hospital_id
        admin_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"pg-adm-{uuid4()}@example.com")
        inv_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"pg-inv-{uuid4()}@example.com")
        pharm_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.PHARMACIST.value, email=f"pg-ph-{uuid4()}@example.com")
        pharm_uid = pharm_u.user_id
        cat, _, _, prod = _setup_inventory_product_and_stock(
            db,
            hospital_id=hosp_id,
            admin_id=admin_u.user_id,
            inv_id=inv_u.user_id,
            batches=[("PG65-LOT", "50", 90)],
            barcode="08909999000888",
        )
        prod_id = UUID(str(prod["product_id"]))
        orders = []
        for i in range(10):
            _, _, _, _, o, oi = _setup_approved_rx_order(
                db, hospital_id=hosp_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="10"
            )
            verify_pharmacy_patient(db, hospital_id=hosp_id, order_id=o.pharmacy_order_id, actor_user_id=pharm_uid, verification_method="mrn_and_dob")
            orders.append((o.pharmacy_order_id, oi.pharmacy_order_item_id))

    # Scenario 1: 10 concurrent reservations competing for 50 units (each wants 10 -> max 5 succeed)
    def _reserve(oid: UUID) -> str:
        with SessionLocal() as s:
            try:
                reserve_inventory_for_pharmacy_order(s, hospital_id=hosp_id, order_id=oid, actor_user_id=pharm_uid)
                return "ok"
            except HTTPException as exc:
                return str(exc.status_code)

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_reserve, [o[0] for o in orders]))

    assert results.count("ok") == 5
    assert results.count("409") == 5

    # Scenario 2: 5 concurrent expiration workers + 1 dispense on expired reservation
    order_ids = [o[0] for o in orders]
    with SessionLocal() as s:
        res_rows = s.scalars(
            select(InventoryReservation).where(
                InventoryReservation.hospital_id == hosp_id,
                InventoryReservation.status.in_(["active", "partially_consumed"]),
            )
        ).all()
        expected_exp = len(res_rows)
        assert expected_exp >= 5
        for r in res_rows:
            r.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.commit()

    def _expire(_: int) -> int:
        with SessionLocal() as s:
            return int(expire_stale_reservations(s, hospital_id=hosp_id, commit=True)["expired_reservations"])

    with ThreadPoolExecutor(max_workers=5) as pool:
        exp_counts = list(pool.map(_expire, range(5)))

    assert sum(exp_counts) == expected_exp

    with SessionLocal() as s:
        summary = get_product_stock_summary(s, hospital_id=hosp_id, product_id=prod_id)
        assert Decimal(str(summary["physical_quantity"])) == Decimal("50")
        assert Decimal(str(summary["reserved_quantity"])) == Decimal("0")
        assert Decimal(str(summary["available_quantity"])) == Decimal("50")
        assert verify_ledger_reconciliation(s, hospital_id=hosp_id)["consistent"] is True

    engine.dispose()
